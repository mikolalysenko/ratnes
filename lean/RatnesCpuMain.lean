import RatnesCheck.Cpu

/-- Entry point of `ratnes-cpu-check`; see `RatnesCheck.Cpu.runCli`. -/
def main (args : List String) : IO UInt32 :=
  RatnesCheck.Cpu.runCli args
