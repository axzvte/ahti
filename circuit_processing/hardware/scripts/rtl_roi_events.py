"""Fixed-frame position tracking with binary or LFSR boundary events.

Position-to-state conversion runs in Python only. The generated RTL contains
fixed equality detectors, without a state ROM or a binary-coordinate decoder.
"""
import re

from rtl_area import FRAME_SIDE

LFSR_TAPS = {6: (0, 1), 8: (0, 2, 3, 4), 9: (0, 4)}


def lfsr_states(bits=9):
    """Audit the complete nonzero period; the old FIR7 default remains 9 bits."""
    if bits not in LFSR_TAPS:
        raise ValueError('Supported LFSR widths are 6, 8 and 9 bits')
    states, seen, value = [], set(), 1
    while value not in seen:
        states.append(value)
        seen.add(value)
        feedback = 0
        for tap in LFSR_TAPS[bits]:
            feedback ^= (value >> tap) & 1
        value = (value >> 1) | (feedback << (bits-1))
    if value != 1 or len(states) != (1 << bits)-1 or 0 in seen:
        raise ValueError(f'Expected a maximal {bits}-bit nonzero LFSR sequence')
    return states


def effective_box(profile, bbox):
    """Intersect ROI and the original window-interior rule before encoding."""
    inputs = profile['ir']['inputs']
    left = max(bbox[0], -min(item['dx'] for item in inputs))
    right = min(bbox[2], FRAME_SIDE-max(item['dx'] for item in inputs))
    top = max(bbox[1], -min(item['dy'] for item in inputs))
    bottom = min(bbox[3], FRAME_SIDE-max(item['dy'] for item in inputs))
    if left >= right or top >= bottom:
        return [0, 0, 0, 0]
    return [left, top, right, bottom]


def emit_event_position(box, *, lfsr=False, side_x=FRAME_SIDE, side_y=FRAME_SIDE, module=None):
    """Flags always describe the current sample, before its accepting edge.

    Compare predecessor states to update flags for the NEXT sample. Only an
    accepted sample can move either coordinates or flags. At row end, x/its
    flag restart and y advances once; at frame end, active stops and y is held.
    """
    left, top, right, bottom = box
    if any(type(side) is not int or not 2 <= side <= FRAME_SIDE for side in (side_x, side_y)):
        raise ValueError('Invalid position grid dimensions')
    empty = list(box) == [0, 0, 0, 0]
    if not empty and not (0 <= left < right <= side_x and 0 <= top < bottom <= side_y):
        raise ValueError('Invalid effective ROI rectangle')
    widths = dict(x=(side_x-1).bit_length(), y=(side_y-1).bit_length())
    codes = {axis: lfsr_states(widths[axis]) if lfsr else list(range(side))
             for axis, side in (('x', side_x), ('y', side_y))}
    if any(len(codes[axis]) < side for axis, side in (('x', side_x), ('y', side_y))):
        raise ValueError('LFSR period is shorter than its position grid')
    module = module or ('roi_lfsr_events' if lfsr else 'roi_binary_events')
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', module):
        raise ValueError('Invalid position module name')
    x, y = ('x_state', 'y_state') if lfsr else ('x', 'y')
    initial_x, initial_y = int(not empty and left == 0), int(not empty and top == 0)

    def flag_updates(axis, low, high, indent):
        state = x if axis == 'x' else y
        side = side_x if axis == 'x' else side_y
        width, states = widths[axis], codes[axis]
        result = []
        if not empty and low > 0:
            result.append(f"{indent}if({state}=={width}'d{states[low-1]}) inside_{axis}<=1'b1;\n")
        if not empty and high < side:
            result.append(f"{indent}if({state}=={width}'d{states[high-1]}) inside_{axis}<=1'b0;\n")
        return ''.join(result)

    if lfsr:
        def shifted(state, width):
            feedback = '^'.join(f'{state}[{tap}]' for tap in LFSR_TAPS[width])
            return '{'+feedback+f',{state}[{width-1}:1]'+'}'
        next_x, next_y = shifted(x, widths['x']), shifted(y, widths['y'])
    else:
        next_x, next_y = "x+1'b1", "y+1'b1"
    wx, wy = widths['x'], widths['y']
    declaration = (f'reg [{wx-1}:0] {x},{y};' if wx == wy else
                   f'reg [{wx-1}:0] {x};\nreg [{wy-1}:0] {y};')
    return f'''// Flags encode the effective half-open ROI {box}.
// {side_x} accepted pixels per row; {side_y} rows per frame. State constants are offline.
module {module}(
 input wire clk,rst_n,frame_start,advance,
 output reg active,
 output wire roi_inside
);
{declaration}
reg inside_x,inside_y;
assign roi_inside=inside_x && inside_y;
always @(posedge clk or negedge rst_n) begin
 if(!rst_n) begin
  active<=0; {x}<={wx}'d{codes['x'][0]}; {y}<={wy}'d{codes['y'][0]};
  inside_x<=1'b{initial_x}; inside_y<=1'b{initial_y};
 end else if(frame_start) begin
  active<=1; {x}<={wx}'d{codes['x'][0]}; {y}<={wy}'d{codes['y'][0]};
  inside_x<=1'b{initial_x}; inside_y<=1'b{initial_y};
 end else if(advance && active) begin
  if({x}=={wx}'d{codes['x'][side_x-1]}) begin
   {x}<={wx}'d{codes['x'][0]}; inside_x<=1'b{initial_x};
   if({y}=={wy}'d{codes['y'][side_y-1]}) active<=0;
   else begin
    {y}<={next_y};
{flag_updates('y', top, bottom, '    ')}   end
  end else begin
   {x}<={next_x};
{flag_updates('x', left, right, '   ')}  end
 end
end
endmodule
'''


def event_control(*, lfsr=False, module=None):
    module = module or ('roi_lfsr_events' if lfsr else 'roi_binary_events')
    return f'''wire accept=in_valid && in_ready;
wire active,roi_inside;
{module} position(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .advance(accept),.active(active),.roi_inside(roi_inside));
assign in_ready=active && rst_n && !frame_start;
wire flip_enable=accept && roi_inside;
'''
