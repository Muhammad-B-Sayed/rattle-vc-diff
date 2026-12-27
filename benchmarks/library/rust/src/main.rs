// MODE SOURCE PATCH EXPECTED OUTPUT COUNT
use std::{env, fs, io, process::ExitCode, time::Instant};

fn run() -> io::Result<u8> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let [mode, source, patch, target, output, count] = args.as_slice() else {
        return Ok(2);
    };
    let Some(count) = count.to_str().and_then(|s| s.parse::<usize>().ok()) else {
        return Ok(2);
    };
    if count == 0 || (mode != "lotlab" && mode != "oxidelta") {
        return Ok(2);
    }
    let source = fs::read(source)?;
    let patch = fs::read(patch)?;
    let expected = fs::read(target)?;
    let mut out = Vec::new();
    let lotlab = mode == "lotlab";
    let options = rxdelta::ApplyOptions::default();
    for i in 0..count {
        if lotlab {
            out.resize(expected.len(), if i % 2 == 0 { 165 } else { 90 });
            out.clear();
        } else {
            out = Vec::new();
        }
        let start = Instant::now();
        if lotlab {
            if let Err(err) = rxdelta::apply(&patch, Some(&source), &mut out, &options) {
                eprintln!("{err}");
                return Ok(1);
            }
        } else {
            match oxidelta::compress::decoder::decode_all(&source, &patch) {
                Ok(decoded) => out = decoded,
                Err(err) => {
                    eprintln!("{err}");
                    return Ok(1);
                }
            }
        }
        let elapsed = start.elapsed();
        if out != expected {
            return Ok(4);
        }
        println!("{}", elapsed.as_nanos());
    }
    fs::write(output, out)?;
    Ok(0)
}

fn main() -> ExitCode {
    ExitCode::from(run().unwrap_or(3))
}
