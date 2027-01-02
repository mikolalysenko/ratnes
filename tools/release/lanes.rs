//! The small subset of Rattle's SIMD library used by the renderer and mixer.
//! Fixed arrays let stable Rust optimize the loops without target intrinsics.
#![allow(non_camel_case_types, dead_code)]

use std::array::from_fn;
use std::ops::{Add, BitAnd, BitOr, BitXor, Mul, Shl, Sub};

pub type u8x8 = Lanes<u8, 8>;
pub type u8x16 = Lanes<u8, 16>;
pub type u8x32 = Lanes<u8, 32>;
pub type u16x16 = Lanes<u16, 16>;
pub type i32x8 = Lanes<i32, 8>;
pub type f64x8 = Lanes<f64, 8>;

#[derive(Clone, Copy)]
pub struct Lanes<T, const N: usize>([T; N]);

impl<T: Copy, const N: usize> Lanes<T, N> {
    pub fn splat(x: T) -> Self { Self([x; N]) }
    pub fn from_array(x: [T; N]) -> Self { Self(x) }
    pub fn to_array(self) -> [T; N] { self.0 }
    pub fn from_slice(x: &[T]) -> Self { Self(x[..N].try_into().unwrap()) }
    pub fn copy_to_slice(self, dst: &mut [T]) { dst[..N].copy_from_slice(&self.0); }
    pub fn cast<D: Cast<T>>(self) -> Lanes<D, N> { Lanes(self.0.map(D::cast)) }
}

pub trait Cast<T> { fn cast(x: T) -> Self; }
impl Cast<u8> for u16 { fn cast(x: u8) -> Self { x.into() } }
impl Cast<i32> for f64 { fn cast(x: i32) -> Self { x.into() } }
impl Cast<f64> for i32 { fn cast(x: f64) -> Self { x as i32 } }

macro_rules! lanes_op {
    ($trait:ident, $op:ident) => {
        impl<T: Copy + $trait<Output = T>, const N: usize> $trait for Lanes<T, N> {
            type Output = Self;
            fn $op(self, rhs: Self) -> Self {
                Self(from_fn(|i| self.0[i].$op(rhs.0[i])))
            }
        }
    }
}
lanes_op!(BitOr, bitor);
lanes_op!(BitAnd, bitand);
lanes_op!(BitXor, bitxor);
lanes_op!(Shl, shl);
lanes_op!(Add, add);
lanes_op!(Mul, mul);

// Unsigned SIMD subtraction wraps each lane, including when overflow checks are on.
impl<const N: usize> Sub for Lanes<u8, N> {
    type Output = Self;
    fn sub(self, rhs: Self) -> Self {
        Self(from_fn(|i| self.0[i].wrapping_sub(rhs.0[i])))
    }
}

impl<const N: usize> Lanes<u8, N> {
    pub fn simd_eq(self, rhs: Self) -> Lanes<bool, N> { Lanes(from_fn(|i| self.0[i] == rhs.0[i])) }
    pub fn simd_ne(self, rhs: Self) -> Lanes<bool, N> { Lanes(from_fn(|i| self.0[i] != rhs.0[i])) }
    pub fn simd_le(self, rhs: Self) -> Lanes<bool, N> { Lanes(from_fn(|i| self.0[i] <= rhs.0[i])) }
    pub fn simd_lt(self, rhs: Self) -> Lanes<bool, N> { Lanes(from_fn(|i| self.0[i] < rhs.0[i])) }
    pub fn swizzle_dyn(self, idx: Self) -> Self {
        Self(from_fn(|i| self.0.get(idx.0[i] as usize).copied().unwrap_or(0)))
    }
}

impl<const N: usize> Lanes<bool, N> {
    pub fn all(self) -> bool { self.0.iter().all(|&v| v) }
    pub fn select<T: Copy>(self, a: Lanes<T, N>, b: Lanes<T, N>) -> Lanes<T, N> {
        Lanes(from_fn(|i| if self.0[i] { a.0[i] } else { b.0[i] }))
    }
    pub fn to_bitmask(self) -> u64 {
        let mut result = 0;
        for i in 0..N { result |= (self.0[i] as u64) << i; }
        result
    }
}

impl i32x8 {
    pub fn deinterleave(self, other: Self) -> (Self, Self) {
        let at = |i: usize| if i < 8 { self.0[i] } else { other.0[i - 8] };
        (Self(from_fn(|i| at(2 * i))), Self(from_fn(|i| at(2 * i + 1))))
    }
    pub fn reduce_or(self) -> i32 { self.0.into_iter().fold(0, |v, x| v | x) }
}

impl f64x8 {
    pub fn mul_add(self, x: Self, y: Self) -> Self {
        Self(from_fn(|i| self.0[i].mul_add(x.0[i], y.0[i])))
    }
}
