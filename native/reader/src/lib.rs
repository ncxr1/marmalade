// SPDX-License-Identifier: AGPL-3.0-or-later
//! Lets the engine read documents with anydoc. engine/reader.cpp is the other side of this.

use anydoc::{ConvertError, Format};

#[repr(C)]
pub enum Is {
    Read,
    Scan,
    Locked,
    Damaged,
    Unknown,
}

/// The bytes are the text, or for a scan the numbers of its pages with commas between them.
#[repr(C)]
pub struct Found {
    is: Is,
    data: *mut u8,
    size: usize,
    count: usize, // how many pages there are
}

fn found(is: Is, text: String, count: usize) -> Found {
    let bytes = Box::leak(text.into_bytes().into_boxed_slice());
    Found { is, data: bytes.as_mut_ptr(), size: bytes.len(), count }
}

fn read(data: &[u8], ending: &str) -> Found {
    let Some(format) = Format::from_bytes(data).or_else(|| Format::from_extension(ending)) else {
        return found(Is::Unknown, String::new(), 0);
    };
    match anydoc::to_markdown_bytes(data, Some(format)) {
        Ok(text) => found(Is::Read, text, 0),
        Err(ConvertError::NeedsOcr { pages, page_count }) => {
            let pages: Vec<String> = pages.iter().map(|page| page.to_string()).collect();
            found(Is::Scan, pages.join(","), page_count as usize)
        }
        Err(ConvertError::Encrypted) => found(Is::Locked, String::new(), 0),
        Err(_) => found(Is::Damaged, String::new(), 0),
    }
}

/// # Safety
/// Both pointers must have that many bytes behind them.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn marmalade_read(data: *const u8, size: usize, ending: *const u8, ending_size: usize) -> Found {
    let (data, ending) = unsafe { (std::slice::from_raw_parts(data, size), std::slice::from_raw_parts(ending, ending_size)) };
    let ending = std::str::from_utf8(ending).unwrap_or("");
    std::panic::catch_unwind(|| read(data, ending)).unwrap_or_else(|_| found(Is::Damaged, String::new(), 0))
}

/// # Safety
/// Only for what marmalade_read gave, once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn marmalade_done(found: Found) {
    drop(unsafe { Box::from_raw(std::ptr::slice_from_raw_parts_mut(found.data, found.size)) });
}
