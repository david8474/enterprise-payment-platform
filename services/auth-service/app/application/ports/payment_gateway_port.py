"""
Application Port: IPaymentGatewayPort
Dependency-inversion contract owned by the application layer.
The HTTP adapter in infrastructure/ implements this.
"""
from abc import ABC, abstractmethod


class IPaymentGatewayPort(ABC):
    @abstractmethod
    async def create_payment(self, payload: dict) -> dict: ...

    @abstractmethod
    async def get_payment(self, payment_id: str) -> dict: ...

    @abstractmethod
    async def refund_payment(self, payment_id: str) -> dict: ...
