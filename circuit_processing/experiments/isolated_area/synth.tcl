# DC bottom-up experiment: map added blocks before protecting their instances.
source [file join [file dirname [info script]] cell_area.tcl]
define_design_lib WORK -path [file join $env(DC_OUT) WORK]
set_app_var target_library [list $env(DC_LIB)]
set_app_var link_library [list * $env(DC_LIB)]
foreach path [split $env(DC_DEPS) "\n"] {
    if {$path ne ""} {read_ddc $path}
}
analyze -format sverilog -library WORK [split $env(DC_SOURCES) "\n"]
elaborate $env(DC_TOP)
current_design $env(DC_TOP)
if {![link] || ![check_design]} {exit 1}

if {$env(DC_FLATTEN_ADDED)} {
    # Optimize the inside of each new block normally; protect only after mapping.
    if {[sizeof_collection [get_cells -hierarchical -filter "is_hierarchical == true"]]} {
        ungroup -all -flatten
    }
}
foreach name [split $env(DC_PROTECT) "\n"] {
    if {$name eq ""} {continue}
    set instances [get_cells -hierarchical -filter "ref_name == $name"]
    if {[sizeof_collection $instances] != 1} {error "Expected one used mapped $name instance"}
    set_dont_touch $instances true
}

set clk [get_ports -quiet clk]
if {[sizeof_collection $clk]} {
    create_clock -name core_clk -period $env(DC_PERIOD) $clk
    set inputs [remove_from_collection [all_inputs] $clk]
} else {
    create_clock -name core_clk -period $env(DC_PERIOD)
    set inputs [all_inputs]
}
set io_delay [expr {0.1 * $env(DC_PERIOD)}]
set_input_delay -clock core_clk $io_delay $inputs
set_output_delay -clock core_clk $io_delay [all_outputs]
set_drive $env(DC_DRIVE) $inputs
set_load $env(DC_LOAD) [all_outputs]

proc inventory {file} {
    set f [open $file w]
    puts $f "name\treference\tarea"
    foreach_in_collection c [get_cells -hierarchical -filter "is_hierarchical == false"] {
        puts $f "[get_object_name $c]\t[get_attribute $c ref_name]\t[mapped_cell_area $c]"
    }
    close $f
}
proc protected_inventory {file} {
    set rows {}
    foreach block [split $::env(DC_PROTECT) "\n"] {
        if {$block eq ""} {continue}
        set instances [get_cells -hierarchical -filter "ref_name == $block"]
        if {[sizeof_collection $instances] != 1} {error "Protected instance lost: $block"}
        foreach_in_collection inst $instances {
            set prefix [get_object_name $inst]
            foreach_in_collection c [get_cells -hierarchical -filter "is_hierarchical == false"] {
                set full [get_object_name $c]
                if {[string first "$prefix/" $full] == 0} {
                    set relative [string range $full [expr {[string length $prefix]+1}] end]
                    lappend rows "$block\t$prefix\t$relative\t[get_attribute $c ref_name]\t[mapped_cell_area $c]"
                }
            }
        }
    }
    set f [open $file w]
    puts $f "block\tinstance\tname\treference\tarea"
    foreach row [lsort $rows] {puts $f $row}
    close $f
}
protected_inventory [file join $env(DC_OUT) protected_before.tsv]
compile
if {![check_design]} {exit 1}
protected_inventory [file join $env(DC_OUT) protected_after.tsv]
inventory [file join $env(DC_OUT) cells.tsv]
report_area -hierarchy > [file join $env(DC_OUT) area.rpt]
report_timing -max_paths 5 > [file join $env(DC_OUT) timing.rpt]
report_constraint -all_violators > [file join $env(DC_OUT) constraints.rpt]
report_units > [file join $env(DC_OUT) units.rpt]
set f [open [file join $env(DC_OUT) timing_status.txt] w]
set path [get_timing_paths -delay_type max -max_paths 1]
if {[sizeof_collection $path]} {
    puts $f "slack=[get_attribute $path slack]"
} else {
    puts $f "no_constrained_path"
}
close $f
write -format ddc -hierarchy -output [file join $env(DC_OUT) mapped.ddc]
write -format verilog -hierarchy -output [file join $env(DC_OUT) mapped.v]
exit 0
