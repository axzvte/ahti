"""Source-derived, combinational eight-point forward FFT with frame ROI control.

The exact inverse used to display image results is outside this area boundary.
Input: one row strip of eight unsigned pixels. Output: eight complex signed32
coefficients, interleaved real/imaginary, natural frequency order.
"""
import hashlib
import json
from pathlib import Path
import tempfile

from c_kernel_encoder import encode_profile
from rtl_emit import emit_graph


def core_profile(root, baseline):
    source = (Path(root)/'kernels/fft8.c').read_text(encoding='utf-8')
    source += '''
void fft8_rtl_forward(int input[8], double output[16]) {
    int real[8], imag[8];
    fft8_forward(input, real, imag);
    for (int k = 0; k < 8; ++k) {
        output[2*k] = real[k];
        output[2*k+1] = imag[k];
    }
}
'''
    descriptor = dict(schema=2, name='fft8_rtl', application='c', source='core.c',
                      entry='fft8_rtl_forward', tile=[1,16], border='replicate',
                      node_policy='marked', baseline=baseline,
                      inputs=[dict(id=f'p{i}', dy=0, dx=i) for i in range(8)],
                      outputs=[dict(dy=0, dx=i) for i in range(16)])
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root/'core.c').write_text(source, encoding='utf-8')
        return encode_profile(descriptor, root)


def selected_site(profile, core, plan):
    if profile['ir']['tile'] != [1,8] or len(profile['ir']['inputs']) != 8:
        raise ValueError('FFT8 requires eight-pixel horizontal input strips')

    def digest_graph(graph):
        def hashed(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
        values = {item['id']: hashed(['pixel', i]) for i, item in enumerate(graph['inputs'])}
        for op in graph['operations']:
            args = [values[a] if isinstance(a, str) else hashed(['constant', a]) for a in op['args']]
            if op['op'] == 'scale' and op['factor'] == 1:
                values[op['id']] = args[0]
            else:
                meta = {k: v for k, v in op.items()
                        if k not in ('id', 'args', 'source_coord', 'call_stack')}
                values[op['id']] = hashed([meta, args])
        return values

    full = [op for op in profile['ir']['operations'] if 'unit_node' in op]
    forward = [op for op in core['ir']['operations'] if 'unit_node' in op]
    if (len(full) != 48 or len(forward) != 48
            or [op['unit_node'] for op in full] != list(range(48))
            or [op['unit_node'] for op in forward] != list(range(48))):
        raise ValueError('FFT8 requires three stages of four complex butterflies')
    actual, expected = digest_graph(profile['ir']), digest_graph(core['ir'])
    if any(actual[a['id']] != expected[b['id']] for a, b in zip(full, forward)):
        raise ValueError('FFT8 forward arithmetic differs from its software graph')
    chosen = [i for i, op in enumerate(full) if op['id'] == plan['node']]
    if len(chosen) != 1 or full[chosen[0]]['unit_node'] != plan['unit_node']:
        raise ValueError('FFT8 selected SSA site/group mismatch')
    return forward[chosen[0]]['id']


def emit_fft8(root, profile, plan, version, bbox, *, control_logic=None):
    if version not in ('baseline', 'processed') or plan['mode'] != 'ir_internal':
        raise ValueError('FFT8 requires a certified internal configuration')
    core = core_profile(root, profile['baseline'])
    site = selected_site(profile, core, plan)
    processed = version == 'processed'
    module = f'fft8_{version}'
    arithmetic = emit_graph(core, module+'_core', plan['exact_nodes'] if processed else [],
                            site if processed else None, plan['bit'],
                            unit_replacements=plan.get('unit_replacements', ()) if processed else ())
    ports, control, enable = '', '', "1'b0"
    if processed:
        left, top, right, bottom = bbox
        left, right = (left+7)//8, right//8
        ports = ' input wire clk,rst_n,frame_start,in_valid,\n output wire in_ready,\n'
        control = f'''wire active;
wire [5:0] x;
wire [8:0] y;
wire accept=in_valid && in_ready;
roi_rect_position #(.STEP_X(8),.STEP_Y(1)) position(
 .clk(clk),.rst_n(rst_n),.frame_start(frame_start),.advance(accept),
 .active(active),.x(x),.y(y));
assign in_ready=active && rst_n && !frame_start;
wire flip_enable=accept && x>=6'd{left} && x<6'd{right} && y>=9'd{top} && y<9'd{bottom};
'''
        if control_logic is not None:
            control = control_logic
        enable = 'flip_enable'
    inputs = ',\n'.join(f' .p{i}($signed({{24\'d0,samples[{8*i} +: 8]}}))' for i in range(8))
    outputs = ',\n'.join(f' .y{i}(coefficients[{32*i} +: 32])' for i in range(16))
    return arithmetic+f'''
// Packed coefficients: bits 64*k+:32 real[k], 64*k+32+:32 imag[k].
module {module}(
{ports} input wire [63:0] samples,
 output wire [511:0] coefficients
);
{control}{module}_core arithmetic(.flip_enable({enable}),
{inputs},
{outputs});
endmodule
'''
