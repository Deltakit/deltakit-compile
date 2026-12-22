---
jupytext:
  text_representation:
    extension: .md
    format_name: myst
    format_version: 0.13
    jupytext_version: 1.19.6
kernelspec:
  display_name: Python 3
  language: python
  name: python3
---

# deltakit-compile

`deltakit-compile` is the compiler of Deltakit. It turns the quantum error correction (QEC)
experiments you write in Python into physical circuits that you can simulate or run. You write an
experiment at the level you need: as logical operations on surface code patches, or gate by gate.
The compiler then lowers it through a stack of [xDSL](https://xdsl.dev) dialects, one compiler pass
at a time, into a physical circuit.

```{figure} logical_assembly_api/guides/images/lattice_surgery.png
:alt: Three rows of surface code patches on a grid: two separate patches, the same two patches joined by a bridge, and the two patches apart again
:width: 420px

A lattice surgery measurement between two distance 3 patches, as the Logical Assembly API lays it
out: the patches merge through a bridge, then split again.
```

With `deltakit-compile`, you can:

- **Write QEC programs at the logical level**: declare surface code patches, prepare and measure
  them, perform lattice surgery between them and add classical control flow with the Logical
  Assembly API (LogASM).
- **Design physical circuits gate by gate**: the Circuit Builder API gives you full control of
  gates, parallelism and measurements, and generates detectors for you.
- **Compile to the circuit you need**: lower a program to Deltakit's physical circuit IR, or export
  it as a [Stim](https://github.com/quantumlib/Stim) circuit.
- **Add noise**: apply noise models such as SD6, SI1000 or phenomenological noise to a circuit.
- **Extend the compiler**: every step is an xDSL pass over open dialects, so you can run the passes
  one by one, inspect the IR between them, and write passes of your own.
- **Work from the command line**: the `deltakit_compile` command runs compiler passes on MLIR
  files and converts between MLIR and Deltakit stim circuits.

## Quick start

The program below builds a physical circuit that prepares a Bell pair and measures it, calls the
circuit from a Logical Assembly program, and compiles the program into a Stim circuit.

```{code-cell} ipython3
from deltakit_compile.frontend.circuit import CircuitBuilder, QubitReg
from deltakit_compile.frontend.logasm import LogAsmBuilder
from deltakit_compile.frontend.logical_assembler import (
    LogicalAssembler,
    LogicalAssemblerConfig,
)
from deltakit_compile.passes.stim.stim_export.pipeline import (
    StimExportPipelineConfig,
)

# A physical circuit that prepares a Bell pair on two qubits and measures them
circuit = CircuitBuilder()
qubits = circuit.add_arg(QubitReg(2))
circuit.gate("R", qubits)
circuit.gate("H", qubits[0])
circuit.gate("CX", qubits)
circuit.add_return(circuit.measure("Z", qubits))
bell_pair = circuit.build("bell_pair")

# A program that declares two qubits and runs the circuit on them
builder = LogAsmBuilder()
register = builder.declare_patch(QubitReg(2))
builder.add_return(builder.call_circuit(bell_pair(register)))
program = builder.build_program()

assembler = LogicalAssembler(
    LogicalAssemblerConfig(
        export_config=StimExportPipelineConfig(),
        stabiliser_flow_config=None,
    ),
)
print(assembler.compile(program).program)
```

Printing `program` shows it as xDSL IR, before it is compiled. To write a program from logical
operations on surface code patches instead, see
[Getting Started with Logical Assembly API](logical_assembly_api/guides/logical_assembly_api.md).

## Next steps

::::{grid} 1 1 2 2
:gutter: 3

:::{grid-item-card} Installation
:link: setup
:link-type: doc

Install `deltakit-compile` from PyPI with `pip` or `uv`.
:::

:::{grid-item-card} Logical Assembly API
:link: logical_assembly_api/index
:link-type: doc

Write QEC experiments as logical operations on surface code patches, from quantum memory to
lattice surgery.
:::

:::{grid-item-card} Logical Assembly examples
:link: logical_assembly_api/examples/index
:link-type: doc

Standard QEC experiments written in LogASM: a CNOT gate, a GHZ state, a Hadamard gate and lattice
surgery.
:::

:::{grid-item-card} Circuit Builder API
:link: circuit_builder_api/index
:link-type: doc

Write physical circuits gate by gate, with detectors, parallelism and control flow.
:::

:::{grid-item-card} Compilation Tutorials
:link: compilation_tutorials/index
:link-type: doc

Run compiler passes on Stim circuits, and write a compiler pass of your own with xDSL.
:::

:::{grid-item-card} API Reference
:link: api/index
:link-type: doc

Every public module, class and function of `deltakit_compile`, with the IRDL definition of each
operation and attribute in its dialects.
:::

::::

```{toctree}
:maxdepth: 1
:hidden:

setup
logical_assembly_api/index
circuit_builder_api/index
compilation_tutorials/index
api/index
```
