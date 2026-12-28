"""The part of FanControl's connection that AcoustiCurve uses."""

from collections.abc import Callable
from typing import ClassVar

import clr
from Grpc.Core import CallOptions

class FanControlRPCClient:
    GetProcessInfo: Callable[
        [clr.ProcessInfoRequest, CallOptions], clr.ProcessInfoReply
    ]
    ListAvailableConfigs: Callable[
        [clr.ListAvailableConfigsRequest, CallOptions], clr.ListAvailableConfigsReply
    ]
    LoadConfig: Callable[[clr.LoadConfigRequest, CallOptions], clr.CommandReply]

class SensorsRPCClient:
    GetAllSensors: Callable[
        [clr.GetAllSensorsRequest, CallOptions], clr.GetAllSensorsReply
    ]
    ReadSensorValues: Callable[
        [clr.ReadSensorValuesRequest, CallOptions], clr.ReadSensorValuesReply
    ]

class IPCFactory:
    GetFanControlClient: ClassVar[Callable[[], FanControlRPCClient]]
    GetSensorClient: ClassVar[Callable[[], SensorsRPCClient]]
