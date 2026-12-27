cmake_minimum_required(VERSION 3.16)
project(vcdiff_memory C CXX)
set(CMAKE_CXX_STANDARD 17)
set(XD3_BUILD_TESTS OFF CACHE BOOL "")
set(XD3_ARMOR OFF CACHE BOOL "")
set(vcdiff_build_exec OFF CACHE BOOL "")
set(GOOGLE "${SOURCES}/open-vcdiff-868f459a8d815125c2457f8c74b12493853100f9")
add_subdirectory("${SOURCES}/xdelta-3422850e9f60639e9bc4c70d081430967550ad1d/xdelta3" xd EXCLUDE_FROM_ALL)
add_subdirectory("${GOOGLE}" google EXCLUDE_FROM_ALL)
set(HD "${SOURCES}/HDiffPatch-06961361340085ddb2a551775dc402172b8ca67c")
add_executable(memory-c memory.cc "${SOURCES}/retro/encodings/encoding_vcdiff.c"
    "${HD}/vcdiff_wrapper/vcpatch_wrapper.c"
    "${HD}/libHDiffPatch/HPatch/patch.c"
    "${HD}/libHDiffPatch/HDiff/private_diff/limit_mem_diff/adler_roll.c")
# The VCDIFF wrapper has no worker argument. Omit the separate HDiff worker runtime.
target_compile_definitions(memory-c PRIVATE _HPATCH_IS_USED_MULTITHREAD=0)
target_include_directories(memory-c PRIVATE "${GOOGLE}/src" "${SOURCES}/retro" "${HD}")
target_link_libraries(memory-c PRIVATE xdelta3lib vcddec_STATIC)

if(ZAZA_OBJECT)
    target_compile_definitions(memory-c PRIVATE HAVE_ZAZA)
    target_link_libraries(memory-c PRIVATE "${ZAZA_OBJECT}")
endif()
