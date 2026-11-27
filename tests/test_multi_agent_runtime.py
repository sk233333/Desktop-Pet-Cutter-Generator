"""AUTH-04：运行时多 Agent 互讨论的纯逻辑与硬上限。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import multi_agent_runtime as mar                        # noqa: E402

EMPTY_FAILURE = {
    "ok": False,
    "reason": "no_agents",
    "rounds": [],
    "transcript": [],
    "consensus": "",
    "conflicts": [],
    "converged": False,
    "stopped": False,
}


def _named_runner(answers):
    """按提示词里的 agent 名字返回答案，便于验证共识与分歧。"""
    def runner(prompt):
        for name, answer in answers.items():
            if f"你是{name}" in prompt:
                return answer
        return ""
    return runner


# ---------------------------------------------------------------- 入口校验
def test_no_agents_and_invalid_agents_return_no_agents():
    runner = lambda prompt: "x"

    for agents in (None, [], (), [123], [{"persona": "只有人设"}], ["   "]):
        assert mar.discuss("问题", agents, runner) == EMPTY_FAILURE


def test_agents_accept_dicts_with_persona():
    seen = []

    def runner(prompt):
        seen.append(prompt)
        return "好"

    out = mar.discuss(
        "今天做什么", [{"name": "甲", "persona": "谨慎的助手"}], runner,
        rounds=1)
    assert out["ok"] is True
    assert "甲" in seen[0] and "谨慎的助手" in seen[0]


# ---------------------------------------------------------------- 多轮互看
def test_two_agents_two_rounds_make_four_calls_and_see_others():
    prompts = []

    def runner(prompt):
        prompts.append(prompt)
        return f"reply-{len(prompts)}"

    out = mar.discuss("怎么打招呼", ["A", "B"], runner, rounds=2)

    assert len(prompts) == 4
    assert out["ok"] is True and out["reason"] == "ok"
    assert [len(item["replies"]) for item in out["rounds"]] == [2, 2]
    assert len(out["transcript"]) == 4

    # 第一轮没有上一轮观点，不留空段
    assert "上一轮" not in prompts[0]
    assert "上一轮" not in prompts[1]

    # 第二轮：别人观点与自己上一轮观点分开列出，不混在一起
    assert "reply-2" in prompts[2] and "你上一轮的观点" in prompts[2]
    assert "- reply-1" in prompts[2] and prompts[2].count("reply-1") == 1
    assert "reply-1" in prompts[3] and "你上一轮的观点" in prompts[3]
    assert "- reply-2" in prompts[3] and prompts[3].count("reply-2") == 1


def test_build_prompt_names_agent_and_omits_empty_previous_section():
    prompt = mar.build_prompt(
        "要不要午睡", {"name": "乙", "persona": "活泼"}, round_no=1,
        previous=[])
    assert "乙" in prompt
    assert "活泼" in prompt
    assert "要不要午睡" in prompt
    assert "上一轮" not in prompt

    with_prev = mar.build_prompt(
        "要不要午睡", "甲", round_no=2,
        previous=[{"agent": "乙", "text": "要睡"}])
    assert "上一轮其他人的观点" in with_prev
    assert "乙：要睡" in with_prev


# ---------------------------------------------------------------- 容错
def test_runner_exception_and_empty_keep_going_and_count_errors():
    def runner(prompt):
        if "你是A" in prompt:
            raise RuntimeError("boom")
        if "你是B" in prompt:
            return None
        return "同意"

    out = mar.discuss("问题", ["A", "B", "C"], runner, rounds=1)

    assert out["ok"] is True
    assert out["errors"] == 2
    assert [reply["text"] for reply in out["rounds"][0]["replies"]] == [
        "", "", "同意"]
    assert [reply["error"] for reply in out["rounds"][0]["replies"]] == [
        True, True, False]
    assert out["rounds"][0]["replies"][0]["error_msg"] == "boom"
    assert out["rounds"][0]["replies"][2]["error_msg"] == ""
    assert len(out["transcript"]) == 3


# ---------------------------------------------------------------- 硬上限
def test_text_length_rounds_and_agent_count_are_clamped():
    calls = []
    assert mar.MAX_AGENTS == 4          # 开会最多 4 只桌宠同桌

    def long_runner(prompt):
        calls.append(prompt)
        return "x" * 999

    out = mar.discuss(
        "问题", ["A", "B", "C", "D", "E"], long_runner,
        rounds=99, max_agents=99, max_chars=9999)

    assert len(out["rounds"]) == mar.MAX_ROUNDS
    assert all(len(item["replies"]) == mar.MAX_AGENTS
               for item in out["rounds"])
    assert len(calls) == mar.MAX_ROUNDS * mar.MAX_AGENTS
    assert all(reply["text"] == "x" * mar.MAX_CHARS
               for item in out["rounds"] for reply in item["replies"])

    got = mar.discuss("问题", ["A"], lambda prompt: "abcdefgh", rounds=1,
                      max_chars=5)
    assert got["rounds"][0]["replies"][0]["text"] == "abcde"


# ---------------------------------------------------------------- 共识
def test_consensus_uses_majority_original_text_ignoring_punctuation():
    out = mar.discuss(
        "问题", ["A", "B", "C"],
        _named_runner({"A": "好的。", "B": "好的！", "C": "不行"}),
        rounds=1)

    assert out["consensus"] == "好的。"
    assert out["conflicts"] == [{"variants": ["好的。", "不行"]}]


def test_consensus_empty_on_tie_but_conflict_is_reported():
    out = mar.discuss(
        "问题", ["A", "B"],
        _named_runner({"A": "是", "B": "否"}),
        rounds=1)

    assert out["consensus"] == ""
    assert out["conflicts"] == [{"variants": ["是", "否"]}]


def test_all_empty_answers_give_empty_consensus_and_no_conflict():
    out = mar.discuss("问题", ["A", "B"], lambda prompt: "  ", rounds=1)

    assert out["ok"] is True
    assert out["errors"] == 2
    assert out["consensus"] == ""
    assert out["conflicts"] == []


# ---------------------------------------------------------------- 摘要
def test_summarize_prefers_consensus_then_falls_back_to_two_answers():
    consensus = {"consensus": "大家都同意", "rounds": []}
    assert mar.summarize(consensus) == "大家都同意"

    fallback = {
        "consensus": "",
        "rounds": [{
            "round": 1,
            "replies": [
                {"agent": "A", "text": "一", "error": False},
                {"agent": "B", "text": "", "error": True},
                {"agent": "C", "text": "二", "error": False},
                {"agent": "D", "text": "三", "error": False},
            ],
        }],
    }
    assert mar.summarize(fallback) == "一；二"


def test_summarize_empty_result_is_empty_and_respects_budget():
    assert mar.summarize({}) == ""
    assert mar.summarize(None) == ""
    assert mar.summarize({"consensus": "", "rounds": []}) == ""
    assert mar.summarize({"consensus": "abcdef"}, max_chars=3) == "abc"


# ---------------------------------------------------------------- 讨论到底 / 严格停止
def test_converged_helper_compares_all_non_empty_replies():
    assert mar.converged([{"text": "统一结论"}, {"text": "统一结论！"}]) is True
    assert mar.converged([{"text": "统一结论"}, {"text": "完全相反"}]) is False
    # 小样本也需至少两方表态
    assert mar.converged([{"text": "只有一条"}]) is False
    assert mar.converged([]) is False
    assert mar.converged([{"text": ""}, {"text": ""}]) is False


def test_converged_helper_accepts_unanimous_agreement_with_different_wording():
    assert mar.converged([
        {"text": "同意。按综合推理、代码与性价比衡量，结论是 DeepSeek"},
        {"text": "同意。最终结论是国内最强 AI 是 DeepSeek，其他模型只在单项领先"},
    ]) is True
    # 任一方明确不同意，措辞再像也不算统一
    assert mar.converged([
        {"text": "同意。结论是 DeepSeek"},
        {"text": "不同意。我认为通义更强"},
    ]) is False


def test_until_done_stops_when_all_replies_explicitly_agree():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return "我选 A，成本低、上线快"
        if len(calls) == 2:
            return "必须选 B，生态成熟、长期维护更稳"
        # 第 2 轮起按协议先表态：措辞不同但都同意
        return "同意。最终结论选 A" if len(calls) % 2 else "同意，结论也是 A，理由一致"

    out = mar.discuss("选 A 还是 B", ["A", "B"], runner, until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 2 and len(calls) == 4
    assert out["conflicts"] == []          # 全员同意，不再显示「分歧」
    assert out["consensus"]


def test_until_done_single_reply_round_is_not_treated_as_converged():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        # 每轮只有一方给出回答，另一方失败（空回答）
        return "我先给结论" if len(calls) % 2 == 1 else ""

    out = mar.discuss("问题", ["A", "B"], runner, until_done=True)

    assert out["converged"] is False and out["stopped"] is False
    assert len(calls) == mar.MAX_UNTIL_ROUNDS * 2   # 不因单条回答提前结束


def test_until_done_stops_early_once_consensus_is_reached():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return "我同意，最终结论是按时发布"

    out = mar.discuss("要不要发布", ["A", "B"], runner, until_done=True)

    assert out["ok"] is True
    assert out["until_done"] is True
    assert out["converged"] is True and out["stopped"] is False
    assert len(out["rounds"]) == 1          # 第一轮就统一，不再追问
    assert len(calls) == 2


def test_lead_same_accepts_short_numeric_conclusion_and_rejects_distinct_choice():
    # 数字短结论允许被更长的说法包含（「2」 vs「我认为1+1等于2」）
    assert mar._lead_same("2。", "我认为1+1等于2。") is True
    assert mar._lead_same("2", "2。不过这是玩笑话") is True
    # 结论本身不同：不能因为句式相同就当成一致
    assert mar._lead_same("我认为应该选 A。", "我认为应该选 B。") is False
    assert mar._lead_same("", "2") is False


def test_until_done_stops_on_first_round_when_leads_agree():
    # 用户实测的 1+1 场景：三人第一轮结论都是 2，且措辞各不相同
    replies = [
        "2。不过按薇塔的三分真七分假，她大概会笑着说“当然是 3 呀~”",
        "2。",
        "我认为1+1等于2。",
    ]
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return replies[len(calls) - 1]

    out = mar.discuss("1+1=多少", ["薇塔", "白厄", "万敌"], runner,
                      until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 1          # 第一轮已统一，不再追问第二轮
    assert len(calls) == 3
    assert out["conflicts"] == []           # 结论一致，不再报「分歧」
    assert out["consensus"] == "2。"        # 取最短那句，不把玩笑话当结论


def test_lead_ignores_answer_label_prefix():
    assert mar._lead_same("结论：2+2=4。这种题不用多想", "2+2=4。") is True
    assert mar._lead_same("答案是 4", "4。") is True


def test_until_done_stops_on_first_round_with_label_prefix():
    # 用户实测 2+2：薇塔带「结论：」前缀、白厄只写 4、万敌带解释
    replies = [
        "结论：2+2=4。这种连规则都懒得藏的送分题，我当然一眼看穿。",
        "4。",
        "2+2=4。\n\n加法就是把两个数量合并：2个再添2个，总数自然是4。",
    ]
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return replies[len(calls) - 1]

    out = mar.discuss("2+2=？", ["薇塔", "白厄", "万敌"], runner,
                      until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 1 and len(calls) == 3
    assert out["conflicts"] == []


def test_lead_strips_agreement_and_keeps_only_numeric_answer():
    # 「同意，结论：2+3=5」要剥掉两层前缀
    assert mar._lead("同意，结论：2+3=5。\n\n理由：整数加法。") == "2+3=5"
    # 第一句以答案开头时只比开头数字，后面的玩笑 / 理由不参与
    assert mar._lead("答案是 5——这种题一眼就看穿。") == "5"
    assert mar._lead_same("答案是 5——这种题一眼就看穿。", "2+3=5。") is True


def test_until_done_stops_on_first_round_for_2_plus_3_scenario():
    # 用户实测 2+3：一人「答案是 5——…」，一人「同意，结论：2+3=5」，一人短答
    replies = [
        "答案是 5——这种连“天慧之眼”都不需要的问题，要是还答错，我就该把"
        "权能还给娑了。理由嘛：2 和 3 凑一块儿就是 5。",
        "同意，结论：2+3=5。\n\n理由：这是最基础的整数加法，2与3相加的"
        "结果就是5，没有争议空间。",
        "2+3=5。\n\n加法表示数量合并，两个单位加三个单位，总数就是五个单位。",
    ]
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return replies[len(calls) - 1]

    out = mar.discuss("2+3=？", ["薇塔", "白厄", "万敌"], runner,
                      until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 1 and len(calls) == 3
    assert out["conflicts"] == []


def test_lead_same_compares_numeric_answers_when_question_asks_a_number():
    assert mar._asks_number("小猪佩奇多少岁？") is True
    assert mar._asks_number("2+3=？") is True
    assert mar._asks_number("选 A 还是 B") is False
    # 中文数字 / 阿拉伯数字 / 带解释的第一句都算同一个答案
    assert mar._lead_same("四岁——官方设定里佩奇就是四岁。",
                          "小猪佩奇4岁。", numeric=True) is True
    assert mar._lead_same("小猪佩奇四岁。", "小猪佩奇4岁。",
                          numeric=True) is True
    assert mar._lead_same("十八个月。", "18 个月。", numeric=True) is True
    # 数值不同仍是分歧
    assert mar._lead_same("小猪佩奇四岁。", "小猪佩奇5岁。",
                          numeric=True) is False
    # 「3 天够了」「3 天不够」数字后挂的解释太长，不能当成同一个结论
    assert mar._lead_same("3 天够了。", "3 天不够。", numeric=True) is False


def test_until_done_stops_on_first_round_for_age_question():
    # 用户实测：薇塔「四岁——…」、白厄「小猪佩奇4岁」、万敌「小猪佩奇四岁」
    replies = [
        "四岁——官方设定里佩奇就是四岁。\n\n她上幼儿园、乔治十八个月，这个"
        "年龄在剧里一直没怎么变。",
        "小猪佩奇4岁。她是幼儿园中班的小朋友，动画设定中明确提到过她的年龄。",
        "小猪佩奇四岁。\n作品设定明确她是四岁，动画里也多次直接说明。",
    ]
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return replies[len(calls) - 1]

    out = mar.discuss("小猪佩奇多少岁？", ["薇塔", "白厄", "万敌"], runner,
                      until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 1 and len(calls) == 3
    assert out["conflicts"] == []


def test_stance_sees_agreement_after_verification_preamble():
    assert mar._stance(
        "核对：白厄所说的“公理体系下必然”和万敌所说的“两个再添两个”，"
        "只是同一算术事实的两种表述，没有事实或逻辑冲突；我上一轮的理由"
        "也未被推翻。\n\n**同意。** 关键理由：标准算术直接给出 4。") == "agree"
    # 开头先讲一堆再明说不同意，仍算不同意
    assert mar._stance(
        "核对完毕：对方的加法解释成立；我上一轮的理由也成立。但是，"
        "我不同意把玩笑当成答案。") == "disagree"


def test_stance_sees_agreement_after_long_bullet_preamble():
    # 用户实测：三行核对后「**同意。**」落在第 158 个实义字符，
    # 旧逻辑只看开头 100 字，导致全员其实一致却一直往下讨论。
    text = (
        "核对下来：\n\n"
        "- 万敌的“局部泡沫、2027—2028前后出清、优质IP和渠道留存”事实与"
        "逻辑都站得住；偏硬的是把窗口压到1—2年，库存和IP热度未必排得那么整齐。\n"
        "- 白厄的“需求真实、定价透支、头部与中腰部两三年分化”成立；"
        "“比普通商品贵30%—50%”更像经验锚，不宜当成精确回归位。\n"
        "- 我上轮说的“转手溢价是泡沫、退潮后缩成更小分层市场”与两者没有实质冲突。\n\n"
        "**同意。** 最关键的一条补充是：先看复购，再看溢价。")
    assert mar._normalize(text).find("同意") > mar.STANCE_WINDOW
    assert mar._stance(text) == "agree"


def test_until_done_converges_when_one_agent_agrees_late():
    calls = []
    late = ("核对下来：\n\n- 万敌的局部泡沫与出清窗口成立；把时间压死偏硬。\n"
            "- 白厄的需求真实、定价透支成立；30%—50% 只能当经验锚。\n"
            "- 我上轮的转手溢价判断与两者没有实质冲突。\n\n"
            "**同意。** 先看复购，再看溢价。")

    def runner(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return "是泡沫，但只有转手溢价是泡沫。"
        if len(calls) == 2:
            return "是局部泡沫，2027—2028 先出清。"
        if len(calls) == 3:
            return "不是整体泡沫，是定价透支。"
        if len(calls) == 4:
            return late
        return "同意。出清的是低质供给。"

    out = mar.discuss("谷子经济是泡沫吗", ["薇塔", "万敌", "白厄"], runner,
                      until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 2 and len(calls) == 6
    assert out["conflicts"] == []


def test_until_done_converges_when_agreement_follows_verification_preamble():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return "我选 A，成本低、上线快"
        if len(calls) == 2:
            return "必须选 B，生态成熟、长期维护更稳"
        if len(calls) == 3:
            return "同意。白厄与万敌的结论都成立。"
        return ("核对完毕：薇塔、白厄的核心结论都成立；我上一轮的理由也成立，"
                "附加措辞不影响事实。\n\n同意。按常规加法，结论必然是同一个。")

    out = mar.discuss("选哪个", ["薇塔", "白厄"], runner, until_done=True)

    assert out["converged"] is True
    assert len(out["rounds"]) == 2 and len(calls) == 4
    assert out["conflicts"] == []


def test_stopped_partial_round_does_not_report_conflicts():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return f"观点{len(calls)}"

    out = mar.discuss("问题", ["A", "B", "C"], runner, until_done=True,
                      should_stop=lambda: len(calls) >= 5)

    assert out["stopped"] is True
    assert [r["agent"] for r in out["rounds"][-1]["replies"]] == ["A", "B"]
    assert out["conflicts"] == []          # 这一轮没走完，不拿残缺切片报分歧


def test_build_prompt_includes_current_time_with_weekday():
    # 模型没有实时时钟：开会 prompt 必须自己带上当前时间（含星期）
    stamp = time.mktime((2026, 11, 27, 10, 30, 0, 0, 0, -1))
    prompt = mar.build_prompt("今天星期几？", "薇塔", round_no=1,
                              previous=[], now=stamp)
    assert "当前时间：2026年11月27日 10:30 星期五" in prompt
    # 只给纯值：不带「以它为准 / 不要自己推算」这类任务框架字样
    assert "以它为准" not in prompt
    assert "不要编造日期" not in prompt
    assert "不要自己推算" not in prompt


def test_discuss_passes_current_time_to_every_prompt():
    stamp = time.mktime((2026, 11, 27, 10, 30, 0, 0, 0, -1))
    prompts = []

    def runner(prompt):
        prompts.append(prompt)
        return "星期五"

    mar.discuss("今天星期几？", ["薇塔", "白厄"], runner, rounds=1, now=stamp)

    assert len(prompts) == 2
    assert all("2026年11月27日 10:30 星期五" in p for p in prompts)


def test_rebuttal_prompt_includes_own_previous_and_asks_to_verify():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return f"观点{len(calls)}"

    mar.discuss("问题", ["A", "B"], runner, until_done=True)

    # 第 2 轮 A 的提示词：带上 A 自己上一轮的观点，并要求先核对再表态
    assert "你上一轮的观点" in calls[2]
    assert "- 观点1" in calls[2]
    assert "实质性分歧" in calls[2]
    assert "不要为了反驳而反驳" in calls[2]


def test_discuss_resumes_same_round_from_paused_agent():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return f"回答{len(calls)}"

    carry = [{"agent": "A", "text": "A 本轮已经说过的话", "index": 0}]
    out = mar.discuss("问题", ["A", "B", "C"], runner, rounds=2,
                      start_round=3, start_offset=1, carry=carry)

    # 第 3 轮只补 B、C，已说过的 A 不再重复；第 4 轮恢复正常
    assert [r["round"] for r in out["rounds"]] == [3, 4]
    assert [r["agent"] for r in out["rounds"][0]["replies"]] == ["B", "C"]
    assert [r["agent"] for r in out["rounds"][1]["replies"]] == ["A", "B", "C"]
    assert len(calls) == 5

    # B 接着本轮 A 的话说，而不是重开一轮
    assert "第3轮讨论" in calls[0]
    assert "本轮已发言者的观点" in calls[0]
    assert "A 本轮已经说过的话" in calls[0]
    assert "上一轮其他人的观点" in calls[2]


def test_discuss_until_done_resume_keeps_total_round_cap():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return f"回答{len(calls)}"

    out = mar.discuss("问题", ["A", "B"], runner, until_done=True,
                      start_round=7)

    # 整场仍以 8 轮为硬上限：从第 7 轮接上只剩 7、8 两轮
    assert [r["round"] for r in out["rounds"]] == [7, 8]
    assert len(calls) == 4


def test_until_done_keeps_rebutting_until_hard_limit():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        # 每轮都给出不同观点，永远不会收敛
        return f"观点{len(calls)}"

    out = mar.discuss("选哪个方案", ["A", "B"], runner, until_done=True)

    assert out["until_done"] is True
    assert out["converged"] is False and out["stopped"] is False
    assert len(out["rounds"]) == mar.MAX_UNTIL_ROUNDS
    assert len(calls) == mar.MAX_UNTIL_ROUNDS * 2
    # 第二轮起换成「反驳 / 同意」的提示
    assert "同意" not in calls[0]
    assert "同意" in calls[2] and "反驳" in calls[2]


def test_should_stop_halts_before_any_agent_call():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return "不该被调用"

    out = mar.discuss("问题", ["A", "B"], runner, rounds=2,
                      should_stop=lambda: True)

    assert calls == []
    assert out["stopped"] is True and out["reason"] == "stopped"
    assert out["rounds"] == []


def test_should_stop_midway_keeps_partial_replies_and_calls_nothing_more():
    calls = []
    state = {"stop": False}

    def runner(prompt):
        calls.append(prompt)
        state["stop"] = True                # 第一条回答后立刻要求停止
        return "我说完了"

    out = mar.discuss("问题", ["A", "B", "C"], runner, rounds=3,
                      should_stop=lambda: state["stop"])

    assert len(calls) == 1
    assert out["stopped"] is True and out["reason"] == "stopped"
    assert [item["agent"] for item in out["rounds"][0]["replies"]] == ["A"]


# ---------------------------------------------------------------- 源码守卫
def test_runtime_module_source_is_side_effect_free():
    src = (ROOT / "desktop_pet" / "multi_agent_runtime.py").read_text(
        encoding="utf-8")

    for token in ("import threading", "subprocess", "arbiter", "open("):
        assert token not in src
