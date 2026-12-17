"""List the VBA engine and harness modules and read their reviewed text sources."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


Kind = Literal['kernel', 'excel', 'harness']
VBA = Path(__file__).resolve().parent / 'vba'


@dataclass(frozen=True)
class VbaModule:
    """One standard module: its project name, its source file and where it may run.

    A kernel module runs in Excel and in LibreOffice. An excel module touches sheets and
    runs in Excel only. A harness module runs only in tests: in CI, and in the test workbook
    of the Mac facts route (tests/engine_facts_mac.py). It is never packaged into the product.

    `pending` marks a module that is listed before its source is written. The lint names
    and counts a pending module that has no file. For any other module a missing file
    fails the lint. A pending module that has a file is linted like every other. No module
    is pending today.

    `needs_engine` marks a harness module that names the engine's kernel modules. It is
    installed only beside them; the other harness modules compile and run without the
    engine.
    """

    name: str
    path: Path
    kind: Kind
    pending: bool = False
    needs_engine: bool = False


ENGINE: tuple[VbaModule, ...] = (
    VbaModule('EngineTypes', VBA / 'engine' / 'EngineTypes.bas', 'kernel'),
    VbaModule('EngineFactFields', VBA / 'engine' / 'EngineFactFields.bas', 'kernel'),
    VbaModule('EngineInputs', VBA / 'engine' / 'EngineInputs.bas', 'kernel'),
    VbaModule('EnginePlan', VBA / 'engine' / 'EnginePlan.bas', 'kernel'),
    VbaModule('EngineFacts', VBA / 'engine' / 'EngineFacts.bas', 'kernel'),
    VbaModule('EnginePolicy', VBA / 'engine' / 'EnginePolicy.bas', 'kernel'),
    VbaModule('EngineKernel', VBA / 'engine' / 'EngineKernel.bas', 'kernel'),
    VbaModule('EngineSheetRead', VBA / 'engine' / 'EngineSheetRead.bas', 'excel'),
    VbaModule('EngineRunner', VBA / 'engine' / 'EngineRunner.bas', 'excel'),
    VbaModule('EngineWriter', VBA / 'engine' / 'EngineWriter.bas', 'excel'),
)
HARNESS: tuple[VbaModule, ...] = (
    VbaModule('ParityCodec', VBA / 'harness' / 'ParityCodec.bas', 'harness'),
    VbaModule('ParityHarness', VBA / 'harness' / 'ParityHarness.bas', 'harness'),
    VbaModule('ParityLoader', VBA / 'harness' / 'ParityLoader.bas', 'harness', needs_engine=True),
    VbaModule('ParityFacts', VBA / 'harness' / 'ParityFacts.bas', 'harness', needs_engine=True),
)


def sources(modules: Sequence[VbaModule]) -> dict[str, str]:
    """Read each module's source as strict ASCII, keyed by module name in the given order."""
    texts: dict[str, str] = {}
    for module in modules:
        if module.name in texts:
            raise ValueError(f'The module list names {module.name} twice.')
        texts[module.name] = module.path.read_text(encoding='ascii')
    return texts
