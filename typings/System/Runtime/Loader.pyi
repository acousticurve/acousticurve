from typing import ClassVar

from System.IO import MemoryStream

class AssemblyLoadContext:
    Default: ClassVar[AssemblyLoadContext]
    def LoadFromStream(self, assembly: MemoryStream) -> object: ...
