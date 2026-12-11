# Copyright 2026 Boopalan Jayaraman
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The building blocks' results, one class per file."""

from .catalog_result import CatalogResult
from .equation_result import EquationResult
from .lookup_result import LookupResult
from .optimise_result import OptimiseResult
from .path_result import PathResult

__all__ = ["CatalogResult", "EquationResult", "LookupResult", "OptimiseResult", "PathResult"]
