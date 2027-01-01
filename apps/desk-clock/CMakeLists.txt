cmake_minimum_required(VERSION 3.21)
project(desk-clock VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)

find_package(Qt6 6.4 REQUIRED COMPONENTS Core Gui Qml Quick QuickControls2 Multimedia)
include(GNUInstallDirs)

add_subdirectory(../common lcc-kit)

# The clock's rules and state, shared by the app and its tests.
add_library(desk-clock-core STATIC
    src/clocklogic.h src/clocklogic.cpp
    src/clockcontroller.h src/clockcontroller.cpp
    src/chimes.h src/chimes.cpp
    src/timerlogic.h src/timerlogic.cpp
    src/timermodel.h src/timermodel.cpp
    src/wiring.h
)
target_include_directories(desk-clock-core PUBLIC src)
target_link_libraries(desk-clock-core PUBLIC Qt6::Core Qt6::Gui lcc-kit)

add_executable(desk-clock src/main.cpp qml.qrc)
target_link_libraries(desk-clock PRIVATE desk-clock-core Qt6::Qml Qt6::Quick Qt6::QuickControls2)

install(TARGETS desk-clock RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES local.lcc.DeskClock.desktop DESTINATION ${CMAKE_INSTALL_DATADIR}/applications)
install(FILES local.lcc.DeskClock.svg DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps)

include(CTest)
if(BUILD_TESTING)
    find_package(Qt6 REQUIRED COMPONENTS Test)
    add_executable(test-desk-clock tests/test_desk_clock.cpp qml.qrc)
    target_link_libraries(test-desk-clock PRIVATE desk-clock-core Qt6::Test Qt6::Qml Qt6::Quick Qt6::QuickControls2)
    add_test(NAME desk-clock COMMAND test-desk-clock)
    set_tests_properties(desk-clock PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
endif()
