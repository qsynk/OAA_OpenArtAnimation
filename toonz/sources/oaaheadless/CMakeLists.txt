add_executable(oaa-headless
    main.cpp
)

target_link_libraries(oaa-headless
    oaapy
    oaacore
    Qt5::Core
    Qt5::Gui
    Qt5::Widgets
)

if(BUILD_ENV_UNIXLIKE AND NOT BUILD_TARGET_WIN)
    install(TARGETS oaa-headless DESTINATION bin)
endif()
