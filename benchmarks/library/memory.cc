// MODE SOURCE PATCH EXPECTED OUTPUT COUNT. Linux only, fresh decoder state per call.
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <google/vcdecoder.h>
#include <xdelta3.h>
#include <encodings/encoding_vcdiff.h>
#include <vcdiff_wrapper/vcpatch_wrapper.h>

#ifdef HAVE_ZAZA
extern "C" bool zaza(const uint8_t*, size_t, const uint8_t*, size_t, uint8_t**, size_t*);
extern "C" void zaza_free(uint8_t*, size_t);
#endif

using Clock = std::chrono::steady_clock;

static std::string load(const char* path) {
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    f.exceptions(std::ios::badbit | std::ios::failbit);
    std::string data(f.tellg(), '\0');
    f.seekg(0);
    f.read(data.data(), data.size());
    return data;
}

int main(int argc, char** argv) try {
    if (argc != 7) return 2;
    const std::string mode = argv[1];
    const bool xd = mode == "xdelta3", google = mode == "open-vcdiff";
    const bool hd = mode == "hpatchz";
#ifdef HAVE_ZAZA
    const bool zig = mode == "zaza";
#else
    constexpr bool zig = false;
#endif
    if (!xd && !google && !hd && !zig && mode != "retroarch") return 2;
    int count = std::stoi(argv[6]);
    if (count <= 0) return 2;
    const auto source = load(argv[2]), patch = load(argv[3]), expected = load(argv[4]);
    std::string out;
    std::string scratch(hd ? 8 << 20 : 0, '\0');
    if (xd || google || hd) out.reserve(expected.size());
    for (int i = 0; i < count; ++i) {
        if (xd || google || hd) out.assign(expected.size(), i % 2 == 0 ? 165 : 90);
        if (google) out.clear();
        uint8_t* owned = nullptr;
        size_t written = 0;
        bool ok;
        const auto start = Clock::now();
        if (xd) {
            usize_t size = 0;
            ok = !xd3_decode_memory(reinterpret_cast<const uint8_t*>(patch.data()), patch.size(),
                                    reinterpret_cast<const uint8_t*>(source.data()), source.size(),
                                    reinterpret_cast<uint8_t*>(out.data()), &size, out.size(), 0);
            written = size;
        } else if (google) {
            open_vcdiff::VCDiffStreamingDecoder decoder;
            if (!decoder.SetMaximumTargetFileSize(expected.size())) return 2;
            decoder.StartDecoding(source.data(), source.size());
            ok = decoder.DecodeChunk(patch.data(), patch.size(), &out) && decoder.FinishDecoding();
            written = out.size();
        } else if (hd) {
            hpatch_TStreamInput src, delta;
            hpatch_TStreamOutput dst;
            const auto* s = reinterpret_cast<const uint8_t*>(source.data());
            const auto* p = reinterpret_cast<const uint8_t*>(patch.data());
            auto* o = reinterpret_cast<uint8_t*>(out.data());
            auto* cache = reinterpret_cast<uint8_t*>(scratch.data());
            mem_as_hStreamInput(&src, s, s + source.size());
            mem_as_hStreamInput(&delta, p, p + patch.size());
            mem_as_hStreamOutput(&dst, o, o + out.size());
            ok = vcpatch_with_cache(&dst, &src, &delta, nullptr, hpatch_TRUE, cache, cache + scratch.size());
            written = dst.streamSize;
#ifdef HAVE_ZAZA
        } else if (zig) {
            ok = zaza(reinterpret_cast<const uint8_t*>(patch.data()), patch.size(),
                      reinterpret_cast<const uint8_t*>(source.data()), source.size(), &owned, &written);
#endif
        } else {
            ok = vcdiff_decode(reinterpret_cast<const uint8_t*>(patch.data()), patch.size(),
                               reinterpret_cast<const uint8_t*>(source.data()), source.size(),
                               &owned, &written);
        }
        const auto end = Clock::now();
        if (!ok) return 1;
        const char* decoded = owned ? reinterpret_cast<const char*>(owned) : out.data();
        if (written != expected.size() || std::memcmp(decoded, expected.data(), written)) return 4;
        if (i == count - 1) {
            std::ofstream f(argv[5], std::ios::binary);
            f.exceptions(std::ios::badbit | std::ios::failbit);
            f.write(decoded, written);
            f.close();
        }
#ifdef HAVE_ZAZA
        if (zig) zaza_free(owned, written);
        else
#endif
            std::free(owned);
        std::cout << std::chrono::duration_cast<std::chrono::nanoseconds>(end - start).count() << '\n';
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 3;
}
