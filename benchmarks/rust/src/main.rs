// File-to-file adapter for published VCDIFF libraries. No reference fallback.
use std::env;
use std::error::Error;
use std::fs::{self, File};
use std::io::{self, Cursor, Read, Seek, SeekFrom};
use std::path::PathBuf;

#[derive(Debug)]
enum Input {
    Patch(Cursor<Vec<u8>>),
    Dictionary(File),
}

impl Read for Input {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        match self {
            Self::Patch(p) => p.read(buf),
            Self::Dictionary(f) => f.read(buf),
        }
    }
    fn read_exact(&mut self, buf: &mut [u8]) -> io::Result<()> {
        match self {
            Self::Patch(p) => p.read_exact(buf),
            Self::Dictionary(f) => f.read_exact(buf),
        }
    }
}
impl Seek for Input {
    fn seek(&mut self, pos: SeekFrom) -> io::Result<u64> {
        match self {
            Self::Patch(p) => p.seek(pos),
            Self::Dictionary(f) => f.seek(pos),
        }
    }
}

fn main() -> Result<(), Box<dyn Error>> {
    let args = env::args_os().skip(1).collect::<Vec<_>>();
    let [kind, source, patch, output] = args.as_slice() else {
        return Err("Expected MODE SOURCE PATCH OUTPUT".into());
    };
    let (src, delta, out) = (
        PathBuf::from(source),
        PathBuf::from(patch),
        PathBuf::from(output),
    );
    match kind.to_str() {
        Some("oxidelta") => {
            oxidelta::io::decode_file(&src, &delta, &out)?;
        }
        Some("xdelta-rs") => xdelta_rs::decode(Some(&src), &delta, &out, &mut |_| {})?,
        Some("vcdiff-decoder") => {
            // apply_patch requires a common Read+Seek type. Keep the patch
            // in memory for its frequent seeks, and read source segments on demand.
            let mut p = Input::Patch(Cursor::new(fs::read(delta)?));
            let mut s = Input::Dictionary(File::open(src)?);
            vcdiff_decoder::apply_patch(&mut p, Some(&mut s), &mut File::create(out)?)?;
        }
        // Secondary measurements include both file reads and the output write too.
        Some("oxidelta-memory") => {
            let result =
                oxidelta::compress::decoder::decode_all(&fs::read(src)?, &fs::read(delta)?)?;
            fs::write(out, result)?;
        }
        Some("vcdiff-decoder-memory") => {
            let mut s = Cursor::new(fs::read(src)?);
            let mut p = Cursor::new(fs::read(delta)?);
            vcdiff_decoder::apply_patch(&mut p, Some(&mut s), &mut File::create(out)?)?;
        }
        _ => return Err("Unknown decoder".into()),
    }
    Ok(())
}
