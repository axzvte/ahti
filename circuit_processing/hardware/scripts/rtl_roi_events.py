"""Fixed-frame position tracking with binary or LFSR boundary events.

Position-to-state conversion runs in Python only. The generated RTL contains
fixed equality detectors, without a state ROM or a binary-coordinate decoder.
"""
from rtl_area import FRAME_SIDE


def lfsr_states():
    """Enumerate and audit the full period of the implemented 9-bit recurrence."""
    states, seen, value = [], set(), 1
    while value not in seen:
        states.append(value)
        seen.add(value)
        value = (value >> 1) | (((value ^ (value >> 4)) & 1) << 8)
    if value != 1 or len(states) != 511 or 0 in seen:
        raise ValueError('Expected a maximal 9-bit nonzero LFSR sequence')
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


def emit_event_position(box, *, lfsr=False):
    """Flags always describe the current sample, before its accepting edge.

    Compare predecessor states to update flags for the NEXT sample. Only an
    accepted sample can move either coordinates or flags. At x=319, x/its flag
    restart and y advances once; at y=319, active stops and y is held.
    """
    left, top, right, bottom = box
    empty = box == [0, 0, 0, 0]
    if not empty and not (0 <= left < right <= FRAME_SIDE and 0 <= top < bottom <= FRAME_SIDE):
        raise ValueError('Invalid effective ROI rectangle')
    codes = lfsr_states() if lfsr else list(range(FRAME_SIDE))
    module = 'roi_lfsr_events' if lfsr else 'roi_binary_events'
    x, y = ('x_state', 'y_state') if lfsr else ('x', 'y')
    initial_x, initial_y = int(not empty and left == 0), int(not empty and top == 0)

    def flag_updates(axis, low, high, indent):
        state = x if axis == 'x' else y
        result = []
        if not empty and low > 0:
            result.append(f"{indent}if({state}==9'd{codes[low-1]}) inside_{axis}<=1'b1;\n")
        if not empty and high < FRAME_SIDE:
            result.append(f"{indent}if({state}==9'd{codes[high-1]}) inside_{axis}<=1'b0;\n")
        return ''.join(result)

    if lfsr:
        next_x = f'{{{x}[0]^{x}[4],{x}[8:1]}}'
        next_y = f'{{{y}[0]^{y}[4],{y}[8:1]}}'
    else:
        next_x, next_y = "x+1'b1", "y+1'b1"
    return f'''// Flags encode the effective half-open ROI {box}.
// 320 accepted pixels per row; 320 rows per frame. State constants are offline.
module {module}(
 input wire clk,rst_n,frame_start,advance,
 output reg active,
 output wire roi_inside
);
reg [8:0] {x},{y};
reg inside_x,inside_y;
assign roi_inside=inside_x && inside_y;
always @(posedge clk or negedge rst_n) begin
 if(!rst_n) begin
  active<=0; {x}<=9'd{codes[0]}; {y}<=9'd{codes[0]};
  inside_x<=1'b{initial_x}; inside_y<=1'b{initial_y};
 end else if(frame_start) begin
  active<=1; {x}<=9'd{codes[0]}; {y}<=9'd{codes[0]};
  inside_x<=1'b{initial_x}; inside_y<=1'b{initial_y};
 end else if(advance && active) begin
  if({x}==9'd{codes[319]}) begin
   {x}<=9'd{codes[0]}; inside_x<=1'b{initial_x};
   if({y}==9'd{codes[319]}) active<=0;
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


def event_control(*, lfsr=False):
    module = 'roi_lfsr_events' if lfsr else 'roi_binary_events'
    return f'''wire accept=in_valid && in_ready;
wire active,roi_inside;
{module} position(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .advance(accept),.active(active),.roi_inside(roi_inside));
assign in_ready=active && rst_n && !frame_start;
wire flip_enable=accept && roi_inside;
'''
