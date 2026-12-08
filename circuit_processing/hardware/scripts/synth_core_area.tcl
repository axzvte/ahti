set app     $::env(DC_APP)
set variant $::env(DC_VARIANT)
set top     "${app}_${variant}"
set out     $::env(DC_OUT)
set period  $::env(DC_PERIOD)

file mkdir "$out/WORK"
define_design_lib WORK -path "$out/WORK"
set_app_var target_library [list $::env(DC_LIB)]
set_app_var link_library [list * $::env(DC_LIB)]

if {![info exists ::env(DC_SOURCES)] || [string trim $::env(DC_SOURCES)] eq ""} {
    puts stderr "Missing DC_SOURCES; run through run_dc_core_area.sh and its RTL manifest"
    exit 1
}
# The launcher verifies hashes and passes this target's complete manifest list.
# Splitting on newlines preserves spaces in project and RTL directory names.
set sources [split $::env(DC_SOURCES) "\n"]
foreach source $sources {
    if {![file readable $source]} {
        puts stderr "Cannot read RTL source: $source"
        exit 1
    }
}
if {![analyze -format sverilog -library WORK $sources]} { exit 1 }
elaborate $top -library WORK
current_design $top
if {![link]} { exit 1 }
if {![check_design]} { exit 1 }

# A virtual clock gives the combinational cores the same I/O timing budget.
set clk [get_ports -quiet clk]
if {[sizeof_collection $clk] > 0} {
    create_clock -name core_clk -period $period $clk
    set data_inputs [remove_from_collection [all_inputs] $clk]
} else {
    create_clock -name core_clk -period $period
    set data_inputs [all_inputs]
}
set io_delay [expr {0.1 * $period}]
set_input_delay -clock core_clk $io_delay $data_inputs
set_output_delay -clock core_clk $io_delay [all_outputs]

compile
if {![check_design]} { exit 1 }
report_area -hierarchy            > "$out/area.rpt"
report_timing -max_paths 5        > "$out/timing.rpt"
report_constraint -all_violators  > "$out/constraints.rpt"
write -format verilog -hierarchy -output "$out/mapped.v"
exit 0
