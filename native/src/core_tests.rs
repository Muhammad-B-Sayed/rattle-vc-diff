use super::{decode, delta, header, window, DecodeError::*};

#[test]
fn whole_patch_and_incremental_windows_agree() {
    // Copy a nonzero source range, then use it as the next window's
    // dictionary for the paired COPY 4, ADD 1 instruction.
    let patch = [
        214, 195, 196, 0, 0, 1, 4, 2, 7, 4, 0, 0, 1, 1, 20, 0, 2, 4, 0, 8, 5, 0, 1, 1, 1, b'!',
        247, 0,
    ];
    let source = b"xxDATAyy";
    let mut all = [b'.'; 12];
    assert_eq!(decode(source, &patch, &mut all), Ok(9));
    assert_eq!(&all, b"DATADATA!...");

    let mut rest = header(&patch).unwrap();
    let mut out = [b'.'; 12];
    assert_eq!(window(source, &mut rest, &mut out, 0), Ok(4));
    assert_eq!(rest, &patch[16..]);
    assert_eq!(&out, b"DATA........");
    assert_eq!(window(source, &mut rest, &mut out, 4), Ok(9));
    assert!(rest.is_empty());
    assert_eq!(out, all);
    assert_eq!(window(source, &mut rest, &mut out, 13), Err(OutputTooSmall));
}

#[test]
fn overlapping_copy_doubles_through_both_block_sizes() {
    // ADD "ab", COPY 193 at address zero. The final block is partial.
    let body = [129, 67, 0, 2, 4, 1, b'a', b'b', 3, 19, 129, 65, 0];
    let mut out = [b'.'; 198];
    assert_eq!(delta(b"", &body, &mut out), Ok(195));
    for (i, &byte) in out[..195].iter().enumerate() {
        assert_eq!(byte, b"ab"[i % 2]);
    }
    assert_eq!(&out[195..], b"...");
}

#[test]
fn repeat_byte_and_fixed_literals_leave_the_tail_alone() {
    let mut out = [b'.'; 6];
    assert_eq!(delta(b"", &[5, 0, 1, 2, 0, b'X', 0, 5], &mut out), Ok(5));
    assert_eq!(&out, b"XXXXX.");
    assert_eq!(delta(b"", &[3, 0, 3, 2, 0, 1, 2, 3, 3, 2], &mut out), Ok(3));
    assert_eq!(&out, b"\x01\x02\x03XX.");
}

#[test]
fn layout_precedes_capacity_and_capacity_precedes_instructions() {
    let body = [4, 0, 0, 1, 1, 20, 1];
    assert_eq!(
        delta(b"DICT", &body[..6], &mut []),
        Err(InvalidWindowBounds)
    );
    assert_eq!(delta(b"DICT", &body, &mut []), Err(OutputTooSmall));
    assert_eq!(delta(b"DICT", &body, &mut [0; 4]), Err(CrossSegmentCopy));
    assert_eq!(delta(b"", &body, &mut [0; 4]), Err(InvalidAddress));
}

#[test]
fn overflow_needs_another_group_in_the_same_delta() {
    let mut rest = &[0, 4, 144, 128, 128, 128, 0][..];
    assert_eq!(window(b"", &mut rest, &mut [], 0), Err(TruncatedVarint));
    assert_eq!(rest, &[0]);
    assert_eq!(
        delta(b"", &[144, 128, 128, 128, 0], &mut []),
        Err(IntegerOverflow)
    );
}

#[test]
fn visitor_checks_external_length_bounds() {
    for (dict, size) in [(usize::MAX, 1), (0, usize::MAX)] {
        let got = super::visit::<super::DecodeError>(dict, size, b"", b"", b"", |_| Ok(()));
        assert_eq!(got, Err(IntegerOverflow));
    }
}
