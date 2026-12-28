"""pythonnet's module for .NET, with FanControl's messages.

The messages have no namespace, which is why pythonnet offers them here.
"""

from collections.abc import Callable, Iterable

AddReference: Callable[[str], object]

class _Ids:
    Add: Callable[[str], None]

class SensorValue:
    HasValue: bool
    Value: float

class SensorMessage:
    Identifier: str
    Type: object
    Name: str
    Origin: str
    Value: SensorValue | None

class _ValueEntry:
    Key: str
    Value: SensorValue

class GetAllSensorsRequest: ...

class GetAllSensorsReply:
    Sensors: Iterable[SensorMessage]

class ReadSensorValuesRequest:
    Ids: _Ids

class ReadSensorValuesReply:
    Values: Iterable[_ValueEntry]

class ProcessInfoRequest: ...

class ProcessInfoReply:
    Process: object
    Version: str

class ListAvailableConfigsRequest: ...

class ListAvailableConfigsReply:
    ConfigFolder: str
    CurrentConfig: str

class LoadConfigRequest:
    Path: str

class CommandReply:
    Status: object
