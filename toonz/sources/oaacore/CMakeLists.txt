# OAA core: engine startup and (from Phase 1) the agent command API.
# Static library linked into OAA executables.

add_library(oaacore STATIC
    ../include/oaa/blenderlibs.h
    ../include/oaa/engine.h
    ../include/oaa/mainthread.h
    blenderlibs.cpp
    engine.cpp
)

target_include_directories(oaacore PUBLIC ../include)

target_link_libraries(oaacore PUBLIC
    Qt5::Core
    Qt5::Gui
    Qt5::Widgets
    toonzlib
    tnzstdfx
    sound
    image
    colorfx
)

if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    target_link_libraries(oaacore PUBLIC ${CMAKE_DL_LIBS})
endif()
