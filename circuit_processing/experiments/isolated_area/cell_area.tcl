# Library cell area is the mapped cost. Some DC versions do not expose it on
# design-cell instances, so resolve the actual linked library reference.
proc mapped_cell_area {cell} {
    set reference [get_attribute $cell ref_name]
    set library_cell [get_lib_cells -quiet -of_objects $cell]
    if {[sizeof_collection $library_cell] != 1} {
        error "Cannot resolve one mapped library cell: [get_object_name $cell], ref=$reference"
    }
    set value [get_attribute $library_cell area]
    if {![string is double -strict $value] || !($value > 0.0)} {
        error "Missing/nonpositive library area: [get_object_name $library_cell], instance=[get_object_name $cell]"
    }
    return $value
}
