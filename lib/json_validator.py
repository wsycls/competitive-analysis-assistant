"""
JSON Schema 校验器 — 自动重试机制。

对 LLM 输出的 JSON 进行 Schema 校验。如果校验失败，
将错误信息反馈给 LLM 重试，最多 N 次。
若全部重试失败，返回明确的错误报告（包含每轮失败原因）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional


# ============================================================================
# 校验结果
# ============================================================================

@dataclass
class ValidationError:
    """单条校验错误。

    Attributes:
        path:     JSON 路径，如 "$.category.attribution"。
        message:  错误描述。
        expected: 期望的值/类型。
        actual:   实际的值/类型。
    """

    path: str
    message: str
    expected: str = ""
    actual: str = ""


@dataclass
class ValidationResult:
    """校验结果。

    Attributes:
        valid:           是否通过校验。
        errors:          错误列表（如果未通过）。
        retry_count:     已重试次数。
        max_retries:     最大重试次数。
        validated_at:    校验时间。
        data:            通过校验的数据（valid=True时）。
    """

    valid: bool
    errors: list[ValidationError] = field(default_factory=list)
    retry_count: int = 0
    max_retries: int = 3
    validated_at: datetime = field(default_factory=datetime.now)
    data: Optional[dict] = None

    def error_summary(self) -> str:
        """生成错误摘要（可反馈给 LLM 修正）。"""
        if self.valid:
            return "No errors."
        lines = [f"JSON validation failed ({len(self.errors)} error(s)):"]
        for err in self.errors:
            lines.append(f"  - {err.path}: {err.message}")
            if err.expected:
                lines.append(f"    expected: {err.expected}")
            if err.actual:
                lines.append(f"    actual: {err.actual}")
        return "\n".join(lines)


# ============================================================================
# 校验器
# ============================================================================

class JsonValidator:
    """
    JSON Schema 校验器。

    两种使用模式：
        1. 离线校验 — 直接传入 JSON 字符串和 Schema，返回 ValidationResult。
        2. 在线重试 — 传入 JSON 字符串、Schema 和 LLM 回调函数，
           校验失败时自动调用 LLM 修正，最多 retry 次。

    Usage:
        validator = JsonValidator()

        # 离线模式
        result = validator.validate(json_string, schema)

        # 在线模式（需要 LLM 回调）
        result = validator.validate_with_retry(
            json_string, schema,
            llm_callback=lambda errors, prev_json: call_llm(errors, prev_json),
            max_retries=3,
        )
    """

    def __init__(self, max_retries: int = 3):
        self.max_retries = max_retries

    # ================================================================
    # 离线校验
    # ================================================================

    def validate(self, json_data: str | dict, schema: dict) -> ValidationResult:
        """
        对 JSON 数据执行 Schema 校验（不重试）。

        Args:
            json_data: JSON 字符串或已解析的字典。
            schema:    JSON Schema。

        Returns:
            ValidationResult。
        """
        # 解析 JSON
        if isinstance(json_data, str):
            try:
                data = json.loads(json_data)
            except json.JSONDecodeError as exc:
                return ValidationResult(
                    valid=False,
                    errors=[
                        ValidationError(
                            path="$",
                            message=f"Invalid JSON syntax: {exc.msg}",
                            expected="Valid JSON",
                            actual=f"Parse error at line {exc.lineno}, col {exc.colno}",
                        )
                    ],
                )
        else:
            data = json_data

        # Schema 校验 — 将 root_schema 传入以解析 $ref
        root_schema = schema
        errors = self._validate_against_schema(data, schema, "$", root_schema)

        if errors:
            return ValidationResult(valid=False, errors=errors)

        return ValidationResult(valid=True, data=data)

    # ================================================================
    # 在线重试校验
    # ================================================================

    def validate_with_retry(
        self,
        json_data: str | dict,
        schema: dict,
        llm_callback: Callable[[str, str], str],
        max_retries: int | None = None,
    ) -> ValidationResult:
        """
        校验 JSON，失败时通过 LLM 回调自动修正。

        Args:
            json_data:      JSON 字符串或字典。
            schema:         JSON Schema。
            llm_callback:   LLM 回调函数，签名为 callback(error_summary: str, prev_json: str) -> str。
                            接收错误摘要和上一次的 JSON，返回修正后的 JSON 字符串。
            max_retries:    最大重试次数，默认使用实例的 max_retries。

        Returns:
            ValidationResult — 如果校验成功 data 为通过的数据。
            如果所有重试耗尽，data 为 None，errors 包含每轮失败原因。
        """
        if max_retries is None:
            max_retries = self.max_retries

        current_json = json_data
        if isinstance(current_json, dict):
            current_json = json.dumps(current_json, ensure_ascii=False, indent=2)

        all_errors: list[ValidationError] = []

        for attempt in range(max_retries + 1):
            result = self.validate(current_json, schema)

            if result.valid:
                result.retry_count = attempt
                result.max_retries = max_retries
                return result

            # 收集错误
            all_errors.extend(result.errors)

            # 最后一次尝试，不再重试
            if attempt >= max_retries:
                break

            # 调用 LLM 修正
            error_summary = result.error_summary()
            try:
                current_json = llm_callback(error_summary, current_json)
            except Exception as exc:
                return ValidationResult(
                    valid=False,
                    errors=all_errors
                    + [
                        ValidationError(
                            path="$",
                            message=f"LLM retry callback failed: {exc}",
                        )
                    ],
                    retry_count=attempt + 1,
                    max_retries=max_retries,
                )

        return ValidationResult(
            valid=False,
            errors=all_errors,
            retry_count=max_retries,
            max_retries=max_retries,
        )

    # ================================================================
    # Schema 校验引擎
    # ================================================================

    def _validate_against_schema(
        self, data: Any, schema: dict, path: str = "$", root_schema: dict | None = None
    ) -> list[ValidationError]:
        """
        递归遍历 JSON 树，逐字段校验。

        支持：
            - type: object, string, array, number, null
            - required 字段检查
            - enum 值检查
            - $ref 引用解析
            - oneOf 联合类型
            - additionalProperties 检查
        """
        errors: list[ValidationError] = []
        resolved = schema

        # ── $ref 引用解析（必须在所有其他检查之前）──
        if "$ref" in schema:
            resolved = self._resolve_ref(schema["$ref"], root_schema or {})
            if resolved is None:
                errors.append(ValidationError(
                    path=path,
                    message=f"Cannot resolve $ref: {schema['$ref']}",
                ))
                return errors
            # 递归用解析后的 schema 校验
            return self._validate_against_schema(data, resolved, path, root_schema)

        schema_type = resolved.get("type")

        # ── null 类型 ──
        if data is None:
            if schema_type not in ("null", None) and "oneOf" not in resolved:
                errors.append(ValidationError(
                    path=path,
                    message="Value is null but schema does not allow null.",
                    expected=schema_type or "non-null",
                    actual="null",
                ))
            return errors

        # ── oneOf 联合类型 ──
        if "oneOf" in resolved:
            return self._validate_oneof(data, resolved, path, root_schema)

        # ── type 检查 ──
        type_map = {
            "string": str,
            "array": list,
            "object": dict,
            "number": (int, float),
            "integer": int,
            "boolean": bool,
        }
        expected_py_type = type_map.get(schema_type) if schema_type else None
        if expected_py_type and not isinstance(data, expected_py_type):
            errors.append(ValidationError(
                path=path,
                message=f"Type mismatch: expected {schema_type}.",
                expected=schema_type,
                actual=type(data).__name__,
            ))
            return errors  # 类型不对，不再深入检查

        # ── object 校验 ──
        if schema_type == "object":
            errors.extend(self._validate_object(data, resolved, path, root_schema))

        # ── array 校验 ──
        elif schema_type == "array":
            errors.extend(self._validate_array(data, resolved, path, root_schema))

        # ── enum 校验 ──
        if "enum" in resolved and data not in resolved["enum"]:
            errors.append(ValidationError(
                path=path,
                message=f"Value not in enum: {data!r}.",
                expected=f"one of {resolved['enum']}",
                actual=str(data),
            ))

        return errors

    def _validate_object(
        self, data: dict, schema: dict, path: str, root_schema: dict | None = None
    ) -> list[ValidationError]:
        """校验 object 类型。"""
        errors: list[ValidationError] = []

        # $ref 引用解析
        resolved_schema = schema
        if "$ref" in schema:
            resolved_schema = self._resolve_ref(schema["$ref"], root_schema or {})
            if resolved_schema is None:
                errors.append(ValidationError(
                    path=path,
                    message=f"Cannot resolve $ref: {schema['$ref']}",
                ))
                return errors

        # required 字段
        for req_field in resolved_schema.get("required", []):
            if req_field not in data:
                errors.append(ValidationError(
                    path=f"{path}.{req_field}",
                    message=f"Required field missing: '{req_field}'.",
                    expected="present",
                    actual="missing",
                ))

        # properties 逐字段校验
        properties = resolved_schema.get("properties", {})
        for prop_name, prop_schema in properties.items():
            if prop_name in data:
                errors.extend(
                    self._validate_against_schema(
                        data[prop_name], prop_schema, f"{path}.{prop_name}", root_schema
                    )
                )

        # additionalProperties
        if not resolved_schema.get("additionalProperties", True):
            allowed = set(properties.keys())
            extra = set(data.keys()) - allowed
            for extra_key in extra:
                errors.append(ValidationError(
                    path=f"{path}.{extra_key}",
                    message=f"Additional property not allowed: '{extra_key}'.",
                    expected="not present",
                    actual="present",
                ))

        return errors

    def _validate_array(
        self, data: list, schema: dict, path: str, root_schema: dict | None = None
    ) -> list[ValidationError]:
        """校验 array 类型。"""
        errors: list[ValidationError] = []
        items_schema = schema.get("items", {})
        for i, item in enumerate(data):
            errors.extend(
                self._validate_against_schema(item, items_schema, f"{path}[{i}]", root_schema)
            )
        return errors

    def _validate_oneof(
        self, data: Any, schema: dict, path: str, root_schema: dict | None = None
    ) -> list[ValidationError]:
        """校验 oneOf — 只需匹配其中一个子 Schema。"""
        sub_schemas = schema.get("oneOf", [])
        best_errors: list[ValidationError] = []

        for i, sub in enumerate(sub_schemas):
            sub_errors = self._validate_against_schema(data, sub, f"{path}[oneOf:{i}]", root_schema)
            if not sub_errors:
                return []  # 匹配成功
            if not best_errors or len(sub_errors) < len(best_errors):
                best_errors = sub_errors

        # 全部不匹配
        best_errors.insert(0, ValidationError(
            path=path,
            message=f"No oneOf alternative matched ({len(sub_schemas)} tried).",
        ))
        return best_errors

    def _resolve_ref(self, ref: str, root_schema: dict) -> dict | None:
        """解析 $ref 引用（仅支持本地 $defs 引用）。"""
        if ref.startswith("#/$defs/"):
            def_name = ref[len("#/$defs/"):]
            return root_schema.get("$defs", {}).get(def_name)
        return None
