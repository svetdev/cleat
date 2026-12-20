// Conformance fixture: known escapes and one function of known complexity.
#![allow(dead_code)]

pub fn read() -> i32 {
    let v: Result<i32, ()> = Ok(1);
    let a = v.unwrap();
    let b = v.expect("never");
    unsafe { a + b }
}

pub fn later() { todo!() }

#[expect(unused_variables)]
pub fn expected(n: i32) {}

#[cfg_attr(not(feature = "std"), allow(unused_imports))]
pub fn conditional() {}

// Decoys: a doc example is a doctest, `unwrap_or` handles the error, a `cfg_attr` that silences nothing.
/// Reads the answer.
///
/// ```
/// let v = sample::checked().unwrap();
/// let w = sample::checked().expect("an answer");
/// ```
#[cfg_attr(docsrs, doc(cfg(feature = "std")))]
pub fn checked() -> Option<i32> {
    let v: Option<i32> = None;
    Some(v.unwrap_or(0) + v.unwrap_or_default())
}

#[ignore]
fn skipped() {}

pub fn branchy(n: i32) -> i32 {
    if n == 1 { return 1; }
    if n == 2 { return 2; }
    if n == 3 { return 3; }
    if n == 4 { return 4; }
    0
}

#[cfg(test)]
mod tests {
    #[test]
    fn reads() {
        assert_eq!(super::checked().unwrap(), 0);
    }
}
