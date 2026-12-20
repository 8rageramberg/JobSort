"""Loader for ``config/nav.yaml`` (municipalities, IT category allow-list, detail budget)."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class NavConfig(BaseModel):
    """Validated contents of ``config/nav.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    municipalities: list[str] = Field(min_length=1)
    occupation_allow: list[str] = Field(default_factory=list)
    daily_detail_budget_s: int = Field(default=600, ge=0)

    @property
    def municipality_set(self) -> frozenset[str]:
        """Casefolded municipality names for the coarse filter."""
        return frozenset(m.casefold() for m in self.municipalities)

    def is_it(self, occupations: list[str]) -> bool:
        """True if the IT filter is off, or any category of the ad is on the allow-list."""
        if not self.occupation_allow:
            return True
        allowed = {a.casefold() for a in self.occupation_allow}
        return any(o.casefold() in allowed for o in occupations)


def load_nav_config(path: Path) -> NavConfig:
    """Load and validate; raises ``ValueError`` if unusable."""
    try:
        return NavConfig.model_validate(yaml.safe_load(path.read_text()))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ValueError(f"invalid NAV config {path}: {exc}") from exc
