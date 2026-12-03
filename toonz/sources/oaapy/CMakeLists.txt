# OAA embedded Python host and the built-in `_oaacore` module.
# Static library; the embedded module lives in the same translation unit as
# oaa::python::initialize() so linkers keep it.

add_library(oaapy STATIC
    ../include/oaa/pythonhost.h
    pythonhost.cpp
)

target_include_directories(oaapy PUBLIC ../include)

target_link_libraries(oaapy PUBLIC
    oaacore
    pybind11::embed
)
