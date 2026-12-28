"""The parts of gRPC for .NET that FanControl's connection needs."""

import System

class StatusCode:
    Unimplemented: StatusCode

class RpcException(System.Exception):
    StatusCode: StatusCode

class CallOptions:
    def __init__(self, headers: None, deadline: System.DateTime) -> None: ...
