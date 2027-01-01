from abc import ABC
from unittest import IsolatedAsyncioTestCase, TestCase


class AsyncContract(ABC):
    """
    Base class of contracts. Their use cases are async, and a plain ``TestCase`` would report them as passed without
    running them: mixing a contract with one raises a TypeError.
    """

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if issubclass(cls, TestCase) and not issubclass(cls, IsolatedAsyncioTestCase):
            raise TypeError(f'{cls.__name__} must extend IsolatedAsyncioTestCase: TestCase does not run async tests')
