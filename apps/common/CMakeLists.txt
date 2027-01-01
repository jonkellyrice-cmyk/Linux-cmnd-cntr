# lcc-kit: small pieces shared by the home-made apps (voice and sounds, window moving).
find_package(Qt6 REQUIRED COMPONENTS Core Gui Multimedia)

find_path(ESPEAK_INCLUDE_DIR espeak-ng/speak_lib.h)
find_library(ESPEAK_LIBRARY espeak-ng)
if(NOT ESPEAK_INCLUDE_DIR OR NOT ESPEAK_LIBRARY)
    message(FATAL_ERROR "espeak-ng (library and headers) is needed for the voice")
endif()

add_library(lcc-kit STATIC
    src/speech.h src/speech.cpp
    src/sound.h src/sound.cpp
    src/windowtools.h src/windowtools.cpp
)
target_include_directories(lcc-kit PUBLIC src PRIVATE ${ESPEAK_INCLUDE_DIR})
target_link_libraries(lcc-kit PUBLIC Qt6::Core Qt6::Gui Qt6::Multimedia PRIVATE ${ESPEAK_LIBRARY})
set_target_properties(lcc-kit PROPERTIES AUTOMOC ON POSITION_INDEPENDENT_CODE ON)
