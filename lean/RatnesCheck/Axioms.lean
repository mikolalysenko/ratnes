/-
  Prints the axioms depended upon by the main exported CPU model definitions.
  Included in `RatnesCheck` so `lake build` displays the axiom audit.
-/
import RatnesModel

#print axioms RatnesModel.Cpu.Ops.adc_value
#print axioms RatnesModel.Cpu.Ops.adc_p
#print axioms RatnesModel.Cpu.Ops.sbc_value
#print axioms RatnesModel.Cpu.Ops.sbc_p
#print axioms RatnesModel.Cpu.Instructions.decode_official
#print axioms RatnesModel.Cpu.Instructions.exec_instr
#print axioms RatnesModel.Cpu.Instructions.step_official
#print axioms RatnesModel.Cpu.Cycles.trace_instr
#print axioms RatnesModel.Cpu.Cycles.trace_official
#print axioms RatnesModel.Cpu.CycleStep.core_pins
#print axioms RatnesModel.Cpu.CycleStep.core_clock_official
#print axioms RatnesModel.Cpu.CycleStep.step_sys
#print axioms RatnesModel.Cpu.CycleStep.run_cycles
#print axioms RatnesModel.Cpu.Bus.trace_instr_bus
#print axioms RatnesModel.Cpu.Bus.exec_instr_bus
#print axioms RatnesModel.Cpu.Bus.step_core_oracle
#print axioms RatnesModel.Cpu.Bus.run_core_oracle
#print axioms RatnesModel.Cpu.Interrupts.sample_lines_spec
#print axioms RatnesModel.Cpu.Interrupts.finish_decision_spec
#print axioms RatnesModel.Cpu.Interrupts.hijack_spec
#print axioms RatnesModel.Cpu.Unofficial.decode_unofficial
#print axioms RatnesModel.Cpu.Unofficial.exec_unoff_instr
#print axioms RatnesModel.Cpu.Unofficial.trace_unoff_instr
#print axioms RatnesModel.Cpu.Unofficial.core_clock_unoff
#print axioms RatnesModel.Cpu.Unofficial.step_sys_unoff
#print axioms RatnesModel.Cpu.Unofficial.run_cycles_unoff
