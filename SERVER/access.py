"""화면이 부를 수 있는 기능과, 지금 요청을 부른 사람."""
from contextvars import ContextVar
from typing import Literal, NamedTuple

from DB.accounts import Account


class Caller(NamedTuple):
    account: Account
    window: str
    jobs: list | None = None      # 이 요청이 맡긴 읽기(ReadJob). 답하기 전에 로그아웃했으면 서버가 되돌린다


caller: ContextVar[Caller] = ContextVar("caller")      # 기본값 없음: 정하지 않고 쓰면 조용히 통과하지 않고 LookupError

_STAFF = ("status upload preview_groups read_start reread read_events cancel_all cancel_current form_names page_images "
          "decide decide_all value_problem parse_value save_doc unpicked save_unpicked export_sheets export_file exported "
          "masked_copy my_results open_result delete_result form_list list_templates logout change_password audit_list audit_values "
          "make_preview make_start make_status make_file make_drop check_status check_doc check_ask check_open check_mark")
_OPEN = "session login first_admin"      # 로그인 전에 부른다
_ADMIN = ("blank_form propose_form form_texts register_form delete_form add_template remove_template "
          "all_results set_keep_days accounts add_account set_role reset_password delete_account suggest_boxes "
          "check_settings set_check set_check_key")
ACCESS: dict[str, Literal["open", "staff", "admin"]] = {
    **dict.fromkeys(_OPEN.split(), "open"), **dict.fromkeys(_STAFF.split(), "staff"), **dict.fromkeys(_ADMIN.split(), "admin")}
