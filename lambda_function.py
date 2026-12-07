"""Shim so the deployed Lambda handler setting `lambda_function.lambda_handler` keeps working."""

from kuberag.handler import lambda_handler

__all__ = ["lambda_handler"]
