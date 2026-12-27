// Wrap the upstream allocator API. Keep its release size limit.
const std = @import("std");
const xdelta = @import("xdelta.zig");

export fn zaza(patch: [*]const u8, pn: usize, src: [*]const u8, sn: usize, bytes: *[*]u8, len: *usize) bool {
    const result = xdelta.apply(std.heap.c_allocator, src[0..sn], patch[0..pn]) catch return false;
    bytes.* = result.ptr;
    len.* = result.len;
    return true;
}

export fn zaza_free(bytes: [*]u8, len: usize) void {
    std.heap.c_allocator.free(bytes[0..len]);
}
