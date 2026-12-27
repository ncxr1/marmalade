# SPDX-License-Identifier: AGPL-3.0-or-later
cmake_minimum_required(VERSION 3.25)
project(marmalade LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
if(NOT MSVC)
  add_compile_options(-Wall -Wextra)
endif()

# The sealed Python that runs what the model writes (backend/marmalade/sandbox.py).
set(WASI ${CMAKE_CURRENT_SOURCE_DIR}/../backend/wasi-python)
if(NOT EXISTS ${WASI}/python.wasm)
  set(ZIP ${CMAKE_CURRENT_BINARY_DIR}/wasi-python.zip)
  file(DOWNLOAD https://github.com/brettcannon/cpython-wasi-build/releases/download/v3.14.11/python-3.14.11-wasi_sdk-24.zip ${ZIP} STATUS GOT)
  file(SHA256 ${ZIP} SUM)
  if(SUM STREQUAL b14b2a33a64ab8b48cc21ab0fcc87d6164de8b60edb174d75a031ccea5112a81)
    file(ARCHIVE_EXTRACT INPUT ${ZIP} DESTINATION ${WASI})
  else()
    message(WARNING "The sealed Python couldn't be fetched, so the model can't run code: ${GOT}")
  endif()
  file(REMOVE ${ZIP})
endif()

find_package(Qt6 6.8 REQUIRED COMPONENTS Gui Network Quick QuickControls2 Test Widgets)
qt_standard_project_setup(REQUIRES 6.8)

qt_add_library(marmalade_ui STATIC)
set_source_files_properties(qml/Theme.qml qml/Store.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)
file(GLOB QML RELATIVE ${CMAKE_CURRENT_SOURCE_DIR} CONFIGURE_DEPENDS qml/*.qml)
foreach(file IN LISTS QML)
  get_filename_component(name ${file} NAME)
  set_source_files_properties(${file} PROPERTIES QT_RESOURCE_ALIAS ${name})
endforeach()
qt_add_qml_module(marmalade_ui
  URI Marmalade
  DEPENDENCIES QtQuick
  OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/module/Marmalade
  QML_FILES ${QML}
  SOURCES
    src/chart.cpp src/chart.h src/chartitem.cpp src/chartitem.h src/client.cpp src/client.h
    src/format.cpp src/format.h src/icon.cpp src/icon.h src/markdown.cpp src/markdown.h
    src/paper.cpp src/paper.h src/writer.cpp src/writer.h
)
target_include_directories(marmalade_ui PUBLIC src)
target_compile_definitions(marmalade_ui PRIVATE MARMALADE_ROOT="${CMAKE_CURRENT_SOURCE_DIR}/..")
target_link_libraries(marmalade_ui PUBLIC Qt6::Gui Qt6::Network Qt6::Quick)
set(ASSETS ../assets/logo.svg ../assets/fonts/Inter-400.woff2 ../assets/fonts/Inter-700.woff2)
qt_add_resources(marmalade_ui "assets" PREFIX "/" BASE ../assets FILES ${ASSETS})

qt_add_executable(marmalade src/main.cpp)
set_target_properties(marmalade PROPERTIES WIN32_EXECUTABLE TRUE)
target_link_libraries(marmalade PRIVATE marmalade_ui marmalade_uiplugin Qt6::QuickControls2 Qt6::Widgets)

enable_testing()
qt_add_executable(native_tests tests/tests.cpp)
target_link_libraries(native_tests PRIVATE marmalade_ui Qt6::Test)
qt_add_executable(screen_tests tests/screens.cpp)
target_compile_definitions(screen_tests PRIVATE SAMPLES="${CMAKE_CURRENT_SOURCE_DIR}/tests/answers.json")
target_link_libraries(screen_tests PRIVATE marmalade_ui marmalade_uiplugin Qt6::QuickControls2 Qt6::Test)
# Qt's own parts are found on the system, not built in.
set_target_properties(marmalade native_tests screen_tests PROPERTIES QT_QML_MODULE_NO_IMPORT_SCAN TRUE)
add_test(NAME native COMMAND native_tests)
add_test(NAME screens COMMAND screen_tests)
set_tests_properties(native screens PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
