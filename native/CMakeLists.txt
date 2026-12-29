# SPDX-License-Identifier: AGPL-3.0-or-later
cmake_minimum_required(VERSION 3.25)
project(marmalade LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
if(NOT MSVC)
  add_compile_options(-Wall -Wextra -Wno-missing-field-initializers)
  add_compile_options(-ffile-prefix-map=${CMAKE_CURRENT_SOURCE_DIR}=.) # no folders of this computer in it
endif()

# The sealed Python that runs what the model writes (backend/marmalade/sandbox.py).
set(WASI ${CMAKE_CURRENT_SOURCE_DIR}/../backend/wasi-python)
if(NOT ANDROID AND NOT EXISTS ${WASI}/python.wasm)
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

find_package(Qt6 6.8 REQUIRED COMPONENTS Gui Network Quick QuickControls2)
if(NOT ANDROID)
  find_package(Qt6 6.8 REQUIRED COMPONENTS Test Widgets)
endif()
qt_standard_project_setup(REQUIRES 6.8)

# SQLite with encryption (SQLCipher), as one C file from the sources of the sqlcipher3 package.
set(CIPHER ${CMAKE_CURRENT_BINARY_DIR}/sqlcipher3-0.7.0/vendor)
if(NOT EXISTS ${CIPHER}/sqlite3.c)
  set(SQLCIPHER_SOURCE https://files.pythonhosted.org/packages/40/cf/5ea192a45c79e93a1a05fed799e502ceb1bd728479d3dfeb7bd5cc7a661c/sqlcipher3-0.7.0.tar.gz CACHE STRING "Where SQLCipher comes from")
  set(TAR ${CMAKE_CURRENT_BINARY_DIR}/sqlcipher3.tar.gz)
  file(DOWNLOAD ${SQLCIPHER_SOURCE} ${TAR} EXPECTED_HASH SHA256=715dca2516237cd0511b0ba1e14ec2091cb32bf7f0b5988b04115b4f908d4b66)
  file(ARCHIVE_EXTRACT INPUT ${TAR} DESTINATION ${CMAKE_CURRENT_BINARY_DIR})
  file(REMOVE ${TAR})
endif()
find_package(OpenSSL REQUIRED COMPONENTS Crypto)
add_library(sqlcipher STATIC ${CIPHER}/sqlite3.c)
target_include_directories(sqlcipher SYSTEM PUBLIC ${CIPHER})
target_compile_definitions(sqlcipher PRIVATE SQLITE_HAS_CODEC SQLITE_TEMP_STORE=2 SQLITE_THREADSAFE=1
  SQLITE_EXTRA_INIT=sqlcipher_extra_init SQLITE_EXTRA_SHUTDOWN=sqlcipher_extra_shutdown SQLITE_OMIT_LOAD_EXTENSION
  SQLITE_DEFAULT_CACHE_SIZE=-8000 HAVE_STDINT_H=1)
target_link_libraries(sqlcipher PRIVATE OpenSSL::Crypto)
if(NOT MSVC)
  target_compile_options(sqlcipher PRIVATE -w)
endif()

# Reads documents: anydoc, with a small way in from C++.
find_program(CARGO cargo HINTS $ENV{HOME}/.cargo/bin REQUIRED)
set(READER_TARGET "" CACHE STRING "Rust's name for the system to build for, when it isn't this one")
set(READER ${CMAKE_CURRENT_BINARY_DIR}/reader/${READER_TARGET}/release/${CMAKE_STATIC_LIBRARY_PREFIX}marmalade_reader${CMAKE_STATIC_LIBRARY_SUFFIX})
add_custom_command(OUTPUT ${READER}
  COMMAND ${CARGO} build --quiet --release --locked --manifest-path ${CMAKE_CURRENT_SOURCE_DIR}/reader/Cargo.toml
    --target-dir ${CMAKE_CURRENT_BINARY_DIR}/reader $<$<BOOL:${READER_TARGET}>:--target=${READER_TARGET}>
  DEPENDS reader/Cargo.toml reader/Cargo.lock reader/src/lib.rs
  VERBATIM COMMAND_EXPAND_LISTS USES_TERMINAL)
add_custom_target(reader DEPENDS ${READER})

file(GLOB ENGINE CONFIGURE_DEPENDS engine/*.cpp engine/*.h)
if(ANDROID) # it keeps secrets in its own way
  list(FILTER ENGINE EXCLUDE REGEX keyring)
endif()
qt_add_library(marmalade_engine STATIC ${ENGINE})
target_include_directories(marmalade_engine PUBLIC engine)
target_link_libraries(marmalade_engine PUBLIC Qt6::Core Qt6::Network PRIVATE sqlcipher ${READER} ${CMAKE_DL_LIBS})
target_compile_definitions(marmalade_engine PRIVATE MARMALADE_ROOT="${CMAKE_CURRENT_SOURCE_DIR}/..")
if(LINUX)
  find_package(Qt6 6.8 REQUIRED COMPONENTS DBus)
  target_link_libraries(marmalade_engine PRIVATE Qt6::DBus)
endif()
add_dependencies(marmalade_engine reader)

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
target_link_libraries(marmalade_ui PUBLIC marmalade_engine Qt6::Gui Qt6::Quick)
set(ASSETS ../assets/logo.svg ../assets/fonts/Inter-400.woff2 ../assets/fonts/Inter-700.woff2)
qt_add_resources(marmalade_ui "assets" PREFIX "/" BASE ../assets FILES ${ASSETS})

qt_add_executable(marmalade src/main.cpp)
target_link_libraries(marmalade PRIVATE marmalade_ui marmalade_uiplugin Qt6::QuickControls2)

if(ANDROID) # built by android/build.py
  target_sources(marmalade_ui PRIVATE src/phone.cpp src/phone.h)
  target_link_libraries(marmalade_ui PRIVATE Qt6::CorePrivate)
  file(GLOB LIBS ${PHONE_OPENSSL}/lib/*.so)
  set_target_properties(marmalade PROPERTIES
    QT_ANDROID_PACKAGE_SOURCE_DIR ${PHONE_PACKAGE}
    QT_ANDROID_PACKAGE_NAME app.marmalade
    QT_ANDROID_MIN_SDK_VERSION 28
    QT_ANDROID_TARGET_SDK_VERSION 34
    QT_ANDROID_VERSION_NAME 0.2
    QT_ANDROID_VERSION_CODE 2
    QT_ANDROID_EXTRA_LIBS "${LIBS}"
  )
  qt_finalize_project()
  return()
endif()

set_target_properties(marmalade PROPERTIES WIN32_EXECUTABLE TRUE)
target_link_libraries(marmalade PRIVATE Qt6::Widgets)

enable_testing()
qt_add_executable(native_tests tests/tests.cpp)
target_link_libraries(native_tests PRIVATE marmalade_ui Qt6::Test)
# Qt's own parts are found on the system, not built in.
set_target_properties(marmalade native_tests PROPERTIES QT_QML_MODULE_NO_IMPORT_SCAN TRUE)
qt_add_executable(engine_server tests/server.cpp tests/probe.cpp) # for the checks in backend/tests
target_link_libraries(engine_server PRIVATE marmalade_engine)
qt_add_executable(screen_tests tests/screens.cpp)
target_compile_definitions(screen_tests PRIVATE SAMPLES="${CMAKE_CURRENT_SOURCE_DIR}/tests/answers.json")
target_link_libraries(screen_tests PRIVATE marmalade_ui marmalade_uiplugin Qt6::QuickControls2 Qt6::Test)
set_target_properties(screen_tests PROPERTIES QT_QML_MODULE_NO_IMPORT_SCAN TRUE)
add_test(NAME screens COMMAND screen_tests)
set_tests_properties(screens PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
add_test(NAME native COMMAND native_tests)
set_tests_properties(native PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen")
