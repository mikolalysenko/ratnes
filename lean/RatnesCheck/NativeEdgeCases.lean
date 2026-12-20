/-
  Kernel-checked (`rfl`) edge-case proofs pinning Lean 4 core primitives and
  `RatnesModel.Prelude` against AnTT (`tools/lean/native_edge_cases.antt`).
-/
import RatnesModel.Prelude

namespace RatnesCheck.NativeEdgeCases

open RatnesModel.Prelude

-- Truncated subtraction (`Prim.Native.Nat.◌-◌` <-> `Nat.sub`)
example : (0 : Nat) - 0 = 0 := rfl
example : (0 : Nat) - 1 = 0 := rfl
example : (0 : Nat) - 255 = 0 := rfl
example : (3 : Nat) - 5 = 0 := rfl
example : (5 : Nat) - 3 = 2 := rfl
example : (5 : Nat) - 0 = 5 := rfl
example : (255 : Nat) - 255 = 0 := rfl
example : (255 : Nat) - 256 = 0 := rfl
example : ((2 : Nat) ^ 65) - ((2 : Nat) ^ 65) = 0 := rfl
example : ((2 : Nat) ^ 64) - ((2 : Nat) ^ 65) = 0 := rfl

-- Division, including division by zero (`Prim.Native.Nat.◌/◌` <-> `Nat.div`)
example : (0 : Nat) / 0 = 0 := rfl
example : (1 : Nat) / 0 = 0 := rfl
example : (5 : Nat) / 0 = 0 := rfl
example : (255 : Nat) / 0 = 0 := rfl
example : ((2 : Nat) ^ 65) / 0 = 0 := rfl
example : (0 : Nat) / 5 = 0 := rfl
example : (7 : Nat) / 2 = 3 := rfl
example : (6 : Nat) / 2 = 3 := rfl
example : (255 : Nat) / 16 = 15 := rfl
example : (256 : Nat) / 256 = 1 := rfl

-- Modulo, including modulo by zero (`Prim.Native.Nat.◌%◌` <-> `Nat.mod`)
example : (0 : Nat) % 0 = 0 := rfl
example : (1 : Nat) % 0 = 1 := rfl
example : (5 : Nat) % 0 = 5 := rfl
example : (255 : Nat) % 0 = 255 := rfl
example : ((2 : Nat) ^ 65) % 0 = (2 : Nat) ^ 65 := rfl
example : (0 : Nat) % 5 = 0 := rfl
example : (7 : Nat) % 2 = 1 := rfl
example : (6 : Nat) % 2 = 0 := rfl
example : (256 : Nat) % 256 = 0 := rfl
example : (65536 : Nat) % 65536 = 0 := rfl

-- Exponentiation (`Prim.Native.Nat.◌^◌` <-> `Nat.pow`)
example : (0 : Nat) ^ 0 = 1 := rfl
example : (0 : Nat) ^ 1 = 0 := rfl
example : (0 : Nat) ^ 5 = 0 := rfl
example : (1 : Nat) ^ 0 = 1 := rfl
example : (5 : Nat) ^ 0 = 1 := rfl
example : (2 : Nat) ^ 8 = 256 := rfl
example : (2 : Nat) ^ 16 = 65536 := rfl

-- Bitwise AND (`Prim.Native.Nat.bit_and` <-> `Nat.land`)
example : Nat.land 0 0 = 0 := rfl
example : Nat.land 0 255 = 0 := rfl
example : Nat.land 255 0 = 0 := rfl
example : Nat.land 255 15 = 15 := rfl
example : Nat.land 170 85 = 0 := rfl
example : Nat.land 170 170 = 170 := rfl
example : Nat.land 4660 255 = 52 := rfl
example : Nat.land 255 4660 = 52 := rfl
example : Nat.land ((2 ^ 70) + 85) ((2 ^ 70) + 51) = (2 ^ 70) + 17 := rfl

-- Bitwise OR (`Prim.Native.Nat.bit_or` <-> `Nat.lor`)
example : Nat.lor 0 0 = 0 := rfl
example : Nat.lor 0 255 = 255 := rfl
example : Nat.lor 255 0 = 255 := rfl
example : Nat.lor 170 85 = 255 := rfl
example : Nat.lor 4608 255 = 4863 := rfl
example : Nat.lor 255 4608 = 4863 := rfl
example : Nat.lor ((2 ^ 70) + 85) ((2 ^ 70) + 51) = (2 ^ 70) + 119 := rfl

-- Bitwise XOR (`Prim.Native.Nat.bit_xor` <-> `Nat.xor`)
example : Nat.xor 0 0 = 0 := rfl
example : Nat.xor 0 255 = 255 := rfl
example : Nat.xor 255 0 = 255 := rfl
example : Nat.xor 255 255 = 0 := rfl
example : Nat.xor 170 85 = 255 := rfl
example : Nat.xor 4660 255 = 4811 := rfl
example : Nat.xor 255 4660 = 4811 := rfl
example : Nat.xor ((2 ^ 70) + 85) ((2 ^ 70) + 51) = 102 := rfl

-- Shifts (`Prim.Native.Nat.shift_left`/`shift_right` <-> `Nat.shiftLeft`/`Nat.shiftRight`)
example : Nat.shiftLeft 0 0 = 0 := rfl
example : Nat.shiftLeft 0 1 = 0 := rfl
example : Nat.shiftLeft 0 100 = 0 := rfl
example : Nat.shiftLeft 1 0 = 1 := rfl
example : Nat.shiftLeft 1 8 = 256 := rfl
example : Nat.shiftLeft 5 3 = 40 := rfl
example : Nat.shiftLeft 1 65 = (2 : Nat) ^ 65 := rfl
example : Nat.shiftRight 0 0 = 0 := rfl
example : Nat.shiftRight 0 1 = 0 := rfl
example : Nat.shiftRight 0 100 = 0 := rfl
example : Nat.shiftRight 5 0 = 5 := rfl
example : Nat.shiftRight 5 1 = 2 := rfl
example : Nat.shiftRight 5 2 = 1 := rfl
example : Nat.shiftRight 5 3 = 0 := rfl
example : Nat.shiftRight 5 100 = 0 := rfl
example : Nat.shiftRight 256 8 = 1 := rfl
example : Nat.shiftRight ((2 ^ 70) + 7) 70 = 1 := rfl

-- min, max, log2
example : Nat.min 0 5 = 0 := rfl
example : Nat.min 5 0 = 0 := rfl
example : Nat.min 3 3 = 3 := rfl
example : Nat.max 0 5 = 5 := rfl
example : Nat.max 5 0 = 5 := rfl
example : Nat.log2 0 = 0 := rfl
example : Nat.log2 1 = 0 := rfl
example : Nat.log2 2 = 1 := rfl
example : Nat.log2 3 = 1 := rfl
example : Nat.log2 4 = 2 := rfl
example : Nat.log2 255 = 7 := rfl
example : Nat.log2 256 = 8 := rfl

-- Boolean comparisons (`native.Bool.{eqb, leb, ltb}` <-> `Nat.{beq, ble, blt}`)
example : Nat.beq 0 0 = true := rfl
example : Nat.beq 0 1 = false := rfl
example : Nat.beq 255 255 = true := rfl
example : Nat.ble 0 0 = true := rfl
example : Nat.ble 0 1 = true := rfl
example : Nat.ble 1 0 = false := rfl
example : Nat.blt 0 0 = false := rfl
example : Nat.blt 0 1 = true := rfl
example : Nat.blt 1 0 = false := rfl

-- List operations (`native.List.*` <-> Lean core `List.*` / `listGetElem?`)
example : ([] : List Nat).length = 0 := rfl
example : ([10, 20] : List Nat).length = 2 := rfl
example : List.getD ([] : List Nat) 0 99 = 99 := rfl
example : List.getD [10, 20] 1 99 = 20 := rfl
example : List.getD [10, 20] 5 99 = 99 := rfl
example : listGetElem? ([] : List Nat) 0 = none := rfl
example : listGetElem? [10, 20] 1 = some 20 := rfl
example : listGetElem? [10, 20] 2 = none := rfl
example : List.take 0 [10, 20] = [] := rfl
example : List.take 5 [10, 20] = [10, 20] := rfl
example : List.drop 0 [10, 20] = [10, 20] := rfl
example : List.drop 5 [10, 20] = [] := rfl
example : List.set ([] : List Nat) 0 7 = [] := rfl
example : List.set [10, 20] 1 7 = [10, 7] := rfl
example : List.set [10, 20] 5 7 = [10, 20] := rfl
example : List.replicate 0 (7 : Nat) = [] := rfl
example : List.replicate 3 (7 : Nat) = [7, 7, 7] := rfl

-- `RattleIntegers.Integer` operations (including zero divisor on `intModulo`!)
example : intDifference 0 0 = Int.ofNat 0 := rfl
example : intDifference 5 3 = Int.ofNat 2 := rfl
example : intDifference 3 5 = Int.negSucc 1 := rfl
example : intDifference 128 256 = Int.negSucc 127 := rfl
example : intDifference 255 256 = Int.negSucc 0 := rfl
example : intAdd (Int.ofNat 5) (Int.negSucc 4) = Int.ofNat 0 := rfl
example : intAdd (Int.ofNat 5) (Int.negSucc 5) = Int.negSucc 0 := rfl
example : intAdd (Int.negSucc 0) (Int.negSucc 0) = Int.negSucc 1 := rfl
example : intSub (Int.ofNat 0) (Int.ofNat 1) = Int.negSucc 0 := rfl
example : intSub (Int.negSucc 127) (Int.ofNat 1) = Int.negSucc 128 := rfl
example : intModulo (Int.ofNat 0) 65536 = 0 := rfl
example : intModulo (Int.ofNat 65536) 65536 = 0 := rfl
example : intModulo (Int.negSucc 0) 65536 = 65535 := rfl
example : intModulo (Int.negSucc 127) 65536 = 65408 := rfl
example : intModulo (Int.negSucc 65535) 65536 = 0 := rfl
example : intModulo (Int.negSucc 65536) 65536 = 65535 := rfl
example : intModulo (Int.ofNat 0) 0 = 0 := rfl
example : intModulo (Int.ofNat 5) 0 = 5 := rfl
example : intModulo (Int.negSucc 0) 0 = 0 := rfl
example : intModulo (Int.negSucc 5) 0 = 0 := rfl
example : intLtb (Int.negSucc 128) (Int.negSucc 127) = true := rfl
example : intLtb (Int.negSucc 127) (Int.negSucc 127) = false := rfl
example : intLtb (Int.negSucc 0) (Int.ofNat 0) = true := rfl
example : intLtb (Int.ofNat 0) (Int.negSucc 0) = false := rfl
example : intLtb (Int.ofNat 127) (Int.ofNat 128) = true := rfl
example : intLtb (Int.ofNat 127) (Int.ofNat 127) = false := rfl

-- Demonstrate the divergence between Lean's `Int.emod` and `RattleIntegers.Integer.modulo` at 0:
example : Int.emod (Int.negSucc 0) 0 = Int.negSucc 0 := rfl
example : intModulo (Int.negSucc 0) 0 = 0 := rfl

end RatnesCheck.NativeEdgeCases
