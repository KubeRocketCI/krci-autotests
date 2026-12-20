from dataclasses import dataclass

from krci_testkit.naming import unique_name


@dataclass(frozen=True)
class ParamChange:
    name: str
    value: str


def build_rerun_param_change() -> ParamChange:
    """COMMIT_MESSAGE is a text param of every Build Pipeline of the pipelines library
    except the gitops ones."""
    return ParamChange(name="COMMIT_MESSAGE", value=f"krci-autotests rerun {unique_name('rrun')}")
