/-
  Core definitions mirroring AnTT's built-in / standard library primitives
  and `RattleIntegers.Integer` used by `crates/cpu/specs/*.antt`.

  Every primitive mapping is pinned by `RatnesCheck.NativeEdgeCases` and
  `tools/lean/native_edge_cases.antt` against AnTT's own definitions in
  `antt/crates/antt-native/modules/Nat.antt`, `antt/lib/native/src/*.antt`,
  and `rattle/logic/semantics/integers/src/Integer.antt`.
-/

namespace RatnesModel.Prelude

/-- Type-level equality matching AnTT's `◌≡◌ : A → A → Type 0`. -/
abbrev AnTTEq {A : Type} (x y : A) : Type := PLift (x = y)

/-- Type-level strict natural inequality matching AnTT's `◌<◌ : ℕ → ℕ → Type 0`. -/
abbrev AnTTLt (a b : Nat) : Type := PLift (a < b)

/-- Type-level natural inequality matching AnTT's `◌≤◌ : ℕ → ℕ → Type 0`. -/
abbrev AnTTLe (a b : Nat) : Type := PLift (a ≤ b)

/-- Type-level negation matching AnTT's `¬ A = A → ⊥` in `Type 0`. -/
abbrev AnTTNot (A : Type) : Type := A → Empty

/-- Boolean conditional matching AnTT's `std.Bool.cond` (for partial application). -/
abbrev anttCond {A : Type} (c : Bool) (t e : A) : A :=
  match c with
  | true => t
  | false => e

/-- Safe list indexing matching AnTT's `native.List.get_elem?`. -/
def listGetElem? {A : Type} : List A → Nat → Option A
  | [], _ => none
  | a :: _, 0 => some a
  | _ :: l, Nat.succ i => listGetElem? l i

/-!
  `RattleIntegers.Integer` operations over Lean's `Int` (`Int.ofNat` = `pos`,
  `Int.negSucc` = `negsuc`), matching `rattle/logic/semantics/integers/src/Integer.antt`
  clause for clause — including division/modulo by zero where `modulo (negsuc m) 0 = 0`
  (unlike Lean's `Int.emod (-1) 0 = -1`).
-/

def intNegative : Nat → Int
  | 0 => Int.ofNat 0
  | Nat.succ n => Int.negSucc n

def intDifference (m n : Nat) : Int :=
  match Nat.ble n m with
  | true => Int.ofNat (m - n)
  | false => Int.negSucc (n - Nat.succ m)

def intPositivePart : Int → Nat
  | Int.ofNat n => n
  | Int.negSucc _ => 0

def intNegativePart : Int → Nat
  | Int.ofNat _ => 0
  | Int.negSucc n => Nat.succ n

def intMagnitude : Int → Nat
  | Int.ofNat n => n
  | Int.negSucc n => Nat.succ n

def intNeg : Int → Int
  | Int.ofNat n => intNegative n
  | Int.negSucc n => Int.ofNat (Nat.succ n)

def intAdd : Int → Int → Int
  | Int.ofNat m, Int.ofNat n => Int.ofNat (m + n)
  | Int.ofNat m, Int.negSucc n => intDifference m (Nat.succ n)
  | Int.negSucc m, Int.ofNat n => intDifference n (Nat.succ m)
  | Int.negSucc m, Int.negSucc n => Int.negSucc (Nat.succ (m + n))

def intSub (a b : Int) : Int :=
  intAdd a (intNeg b)

def intMul : Int → Int → Int
  | Int.ofNat m, Int.ofNat n => Int.ofNat (m * n)
  | Int.ofNat m, Int.negSucc n => intNegative (m * Nat.succ n)
  | Int.negSucc m, Int.ofNat n => intNegative (Nat.succ m * n)
  | Int.negSucc m, Int.negSucc n => Int.ofNat (Nat.succ m * Nat.succ n)

def intDiv : Int → Int → Int
  | Int.ofNat m, Int.ofNat n => Int.ofNat (m / n)
  | Int.ofNat m, Int.negSucc n => intNegative (m / Nat.succ n)
  | Int.negSucc m, Int.ofNat n => intNegative (Nat.succ m / n)
  | Int.negSucc m, Int.negSucc n => Int.ofNat (Nat.succ m / Nat.succ n)

def intRem : Int → Int → Int
  | Int.ofNat m, b => Int.ofNat (m % intMagnitude b)
  | Int.negSucc m, b => intNegative (Nat.succ m % intMagnitude b)

def intFloorDiv : Int → Nat → Int
  | Int.ofNat m, n => Int.ofNat (m / n)
  | Int.negSucc m, n => Int.negSucc (m / n)

def intModulo : Int → Nat → Nat
  | Int.ofNat m, n => m % n
  | Int.negSucc m, n => n - Nat.succ (m % n)

def intEqb (a b : Int) : Bool :=
  Nat.beq (intPositivePart a + intNegativePart b) (intPositivePart b + intNegativePart a)

def intLeb (a b : Int) : Bool :=
  Nat.ble (intPositivePart a + intNegativePart b) (intPositivePart b + intNegativePart a)

def intLtb (a b : Int) : Bool :=
  Nat.blt (intPositivePart a + intNegativePart b) (intPositivePart b + intNegativePart a)

end RatnesModel.Prelude
