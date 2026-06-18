import json
import os
import time
from datetime import datetime
from config import (DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL,
                    LLM_TEMPERATURE, LLM_TIMEOUT, SIMULATION_MODE)

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None


def load_json(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(filepath, data):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_prompt(prompt_name, prompts_dir):
    prompt_path = os.path.join(prompts_dir, prompt_name)
    with open(prompt_path, "r", encoding="utf-8") as f:
        return f.read().strip()


def _mock_llm_response(system_prompt, user_prompt):
    """Return pre-crafted mock responses based on the prompt content."""
    prompt_key = ""
    # Check evaluator FIRST (its prompt mentions "nudge"/"gap" but is distinct)
    if "质量评估" in system_prompt or "评估标准" in system_prompt:
        if "Nudge" in user_prompt:
            prompt_key = "eval_nudge"
        else:
            prompt_key = "eval_gap"
    elif "学习数据分析" in system_prompt:
        prompt_key = "trace_summary"
    elif "缺口分析" in system_prompt:
        if "Evaluator Feedback" in user_prompt:
            prompt_key = "gap_refine"
        else:
            prompt_key = "gap_detection"
    elif "行动导向型导师" in system_prompt:
        if "Evaluator Feedback" in user_prompt:
            prompt_key = "nudge_refine"
        else:
            prompt_key = "nudge_generation"

    mocks = {
        "trace_summary": {
            "overall_assessment": "该学生在Python编程基础中表现不均衡，简单概念掌握较好，但函数、作用域、递归等进阶概念存在明显薄弱环节。",
            "strong_topics": ["变量与基本类型", "列表与索引", "字符串方法"],
            "weak_topics": ["变量作用域", "默认参数陷阱", "递归", "列表推导式", "列表操作"],
            "risk_signals": [
                "print/return混淆在多个主题中重复出现（ERR_004, ERR_012），表明核心概念未真正理解",
                "递归函数缺少基线条件，可能对递归思维整体理解不足",
                "默认参数陷阱两次都未能正确修复，属于深层认知盲区"
            ],
            "learning_style_observation": "学生属于passive_reader类型，笔记数量多于练习数量，倾向于阅读而非实践。建议增加动手编码机会。"
        },
        "gap_detection": {
            "confirmed_gaps": [
                {
                    "topic": "变量作用域 (Scope)",
                    "gap_type": "misconception",
                    "description": "学生不理解global关键字的作用，多次在函数内直接修改全局变量失败",
                    "root_cause": "对Python LEGB作用域规则缺乏系统性理解，不清楚局部变量与全局变量的区别",
                    "severity": "high",
                    "evidence": "EX_009和EX_021均因缺少global声明而错误，repeat_count=2"
                },
                {
                    "topic": "函数基础",
                    "gap_type": "misconception",
                    "description": "反复混淆print和return，无法正确区分输出到终端和函数返回值",
                    "root_cause": "对函数的本质（输入→处理→输出）理解不完整，将'看到结果'等同于'返回结果'",
                    "severity": "critical",
                    "evidence": "ERR_004和ERR_012为同一错误的重复，repeat_count高达3次"
                },
                {
                    "topic": "递归 (Recursion)",
                    "gap_type": "knowledge_gap",
                    "description": "编写递归函数时忘记基线条件，导致无限递归",
                    "root_cause": "对递归的两要素（基线条件+递归条件）理解不完整",
                    "severity": "high",
                    "evidence": "EX_015和EX_024均缺少终止条件，ERR_010标记为unresolved且repeat_count=2"
                },
                {
                    "topic": "默认参数陷阱",
                    "gap_type": "misconception",
                    "description": "两次均使用可变对象作为默认参数，未掌握正确写法",
                    "root_cause": "不理解Python默认参数在函数定义时求值的特性",
                    "severity": "high",
                    "evidence": "EX_010和EX_022均使用my_list=[]，self_rated_understanding仅1/5"
                },
                {
                    "topic": "遍历字典",
                    "gap_type": "skill_gap",
                    "description": "for k in dict默认遍历键，学生误以为遍历值",
                    "root_cause": "对字典迭代协议理解不清",
                    "severity": "medium",
                    "evidence": "EX_013和EX_023犯同样错误，ERR_008 unresolved且repeat_count=2"
                },
                {
                    "topic": "列表操作",
                    "gap_type": "misconception",
                    "description": "在遍历列表时使用remove()删除元素，导致漏删或索引错乱",
                    "root_cause": "不理解迭代器与列表修改的冲突机制",
                    "severity": "medium",
                    "evidence": "EX_017和EX_025均使用for+remove反模式"
                }
            ],
            "overall_diagnosis": "学生存在多个核心概念误解（misconception），尤其是作用域、return语义、递归基线条件。这些问题在多个主题中交叉出现，说明不是孤立的知识点遗漏，而是对Python核心机制的理解存在系统性缺陷。",
            "recommended_focus_order": ["函数基础", "变量作用域", "递归", "默认参数陷阱", "遍历字典", "列表操作"]
        },
        "gap_refine": {
            "confirmed_gaps": [
                {
                    "topic": "函数基础 — print/return混淆",
                    "gap_type": "misconception",
                    "description": "3次重复犯print/return混淆错误，是最严重且最顽固的知识缺口",
                    "root_cause": "对函数的返回值语义完全未建立正确心智模型",
                    "severity": "critical",
                    "evidence": "ERR_004→ERR_012，repeat_count=3，跨越两周仍未能自纠"
                },
                {
                    "topic": "变量作用域",
                    "gap_type": "misconception",
                    "description": "不理解global关键字，多次在函数内直接修改全局变量",
                    "root_cause": "LEGB作用域规则系统性缺失",
                    "severity": "high",
                    "evidence": "EX_009, EX_021均失败，自评仅2/5"
                },
                {
                    "topic": "递归",
                    "gap_type": "knowledge_gap",
                    "description": "编写递归函数时遗漏基线条件",
                    "root_cause": "递归两要素概念不完整",
                    "severity": "high",
                    "evidence": "EX_015, EX_024均无base case"
                },
                {
                    "topic": "默认参数陷阱",
                    "gap_type": "misconception",
                    "description": "可变默认参数的陷阱两次均未能识别和规避",
                    "root_cause": "不理解函数定义时求值的行为",
                    "severity": "high",
                    "evidence": "EX_010, EX_022两次均用my_list=[]"
                },
                {
                    "topic": "字典迭代",
                    "gap_type": "skill_gap",
                    "description": "混淆dict.keys()与dict.values()",
                    "root_cause": "字典迭代协议理解不清",
                    "severity": "medium",
                    "evidence": "EX_013, EX_023重复犯错"
                },
                {
                    "topic": "列表遍历时修改",
                    "gap_type": "misconception",
                    "description": "for循环中remove的反模式",
                    "root_cause": "迭代器失效机制认知缺失",
                    "severity": "medium",
                    "evidence": "EX_017, EX_025"
                }
            ],
            "overall_diagnosis": "根据反馈意见重新审视后确认：print/return混淆是最关键的阻塞点，应优先解决。该问题贯穿多个主题，是后续学习的认知瓶颈。",
            "recommended_focus_order": ["函数基础", "变量作用域", "递归", "默认参数陷阱", "字典迭代", "列表遍历时修改"]
        },
        "nudge_generation": {
            "nudges": [
                {
                    "gap_topic": "函数基础 — print/return混淆",
                    "provocation": "你写了三次print代替return——如果函数只是'打印'结果，那函数的调用者怎么拿到数据？",
                    "practice_nudge": "试试写一个add(3,4)，用result = add(3,4)接收返回值。如果你用了print，result会是什么？亲自验证一下。",
                    "reflection_nudge": "你在EX_008和EX_018都用了print而不是return。你觉得'把答案显示在屏幕上'和'把答案交给调用者'是一回事吗？",
                    "recommended_question_ids": ["Q066", "Q067", "Q069"]
                },
                {
                    "gap_topic": "变量作用域",
                    "provocation": "你在函数里写 count = count + 1，Python怎么知道你是在创建新变量还是修改外面的变量？",
                    "practice_nudge": "写一个函数修改全局变量x。不加global会怎样？加了又会怎样？两边都试一遍。",
                    "reflection_nudge": "你两次都在作用域题目上失手了。想想看，Python遇到函数里的赋值语句时，它的第一反应是什么？",
                    "recommended_question_ids": ["Q071", "Q072"]
                },
                {
                    "gap_topic": "递归",
                    "provocation": "你的factorial(n)没有停止条件——那它什么时候停下来？还是说永远不会？",
                    "practice_nudge": "写factorial(3)，手动展开调用过程。第一步应该先写什么？",
                    "reflection_nudge": "递归里缺少'什么时候停'就像while循环忘记更新条件。你觉得这两件事有什么共同点？",
                    "recommended_question_ids": ["Q087", "Q086"]
                },
                {
                    "gap_topic": "默认参数陷阱",
                    "provocation": "你两次都写了my_list=[]当默认参数。那如果连续调用两次这个函数，第二次的列表里会有第一次的数据吗？为什么？",
                    "practice_nudge": "写一个函数用None当默认参数，在函数体内初始化空列表。这和直接用[]有什么区别？跑一下看看。",
                    "reflection_nudge": "你记住了'不能用可变对象'但两次还是用错了——是因为理解了原因，还是只是记住了结论？",
                    "recommended_question_ids": ["Q075", "Q068"]
                },
                {
                    "gap_topic": "字典迭代",
                    "provocation": "for k in d 你觉得遍历的是键还是值？那如果d = {'a':1,'b':2}，打印出来会是什么？",
                    "practice_nudge": "分别用for k in d、for v in d.values()、for k,v in d.items()遍历同一个字典，观察输出差异。",
                    "reflection_nudge": "你两次都把'键'当成了'值'。你觉得Python为什么默认遍历键而不是值？这背后有什么设计理由？",
                    "recommended_question_ids": ["Q032", "Q035", "Q036"]
                },
                {
                    "gap_topic": "列表遍历时修改",
                    "provocation": "for n in nums: nums.remove(n) —— 如果nums=[1,2,2,3]，删除第一个2之后迭代器会跳到哪里？",
                    "practice_nudge": "用列表推导式 [n for n in nums if n != 2] 替换 for+remove 方案。对比两种写法的结果。",
                    "reflection_nudge": "在遍历中删除元素就像坐在火车上拆铁轨。你觉得这种比喻贴切吗？为什么？",
                    "recommended_question_ids": ["Q062", "Q024"]
                }
            ],
            "closing_challenge": "你的笔记记得很好，但代码写得不够多。从print/return这个问题开始——它是你最顽固的敌人。如果你能用return的正确方式重写EX_008和EX_018，那你已经赢了这一局。"
        },
        "nudge_refine": {
            "nudges": [
                {
                    "gap_topic": "函数基础 — print/return混淆",
                    "provocation": "三次犯错意味着你还没有真正理解。现在闭上眼，问自己：result = add(2,3) 如果add里面是print，result会等于几？",
                    "practice_nudge": "在Python解释器里依次执行：def f(x): print(x) 和 y = f(5)，然后检查y的值。再执行 def g(x): return x 和 z = g(5)。对比 y 和 z。",
                    "reflection_nudge": "print把东西扔到屏幕上，return把东西交回给调用者。你能想到一个生活中的类比吗？比如喇叭和对讲机。",
                    "recommended_question_ids": ["Q066", "Q067"]
                },
                {
                    "gap_topic": "变量作用域",
                    "provocation": "Python看到函数内的 count = count + 1，会认为你在读一个还没创建的局部变量。global就是告诉它'往外看'。",
                    "practice_nudge": "写两版代码：一版不加global（观察报错信息），一版加global（观察成功行为）。报错信息本身就是教材。",
                    "reflection_nudge": "如果Python默认允许函数内直接改全局变量，会导致什么混乱？'保护性设计'的理解比记住global关键字更重要。",
                    "recommended_question_ids": ["Q071", "Q075"]
                },
                {
                    "gap_topic": "递归",
                    "provocation": "没有基线条件的递归，就像一扇没有把手的门——你一直在推，但它永远不会开。",
                    "practice_nudge": "用纸笔模拟 factorial(3) 的完整调用栈：factorial(3) → 3*factorial(2) → 3*2*factorial(1) → ???  问号处应该写什么？",
                    "reflection_nudge": "递归和while循环都需要一个'退出条件'。如果你能把while循环的终止条件写对，递归的基线条件其实是一回事。",
                    "recommended_question_ids": ["Q087", "Q086"]
                },
                {
                    "gap_topic": "默认参数陷阱",
                    "provocation": "def f(a, b=[]): return b —— 调用 f(1), f(2), f(3)，看看b是不是越变越长。这个'列表共享'现象就是陷阱的本质。",
                    "practice_nudge": "把默认值改为None，在函数体内 if b is None: b = []。这是Python的惯用写法。跑一遍，对比前后差异。",
                    "reflection_nudge": "默认参数在def语句执行时就创建了，不是每次调用时创建。这个'一次创建、多次复用'的行为就是根源。",
                    "recommended_question_ids": ["Q075"]
                },
                {
                    "gap_topic": "字典迭代",
                    "provocation": "for x in d 打印出来的都是键，不是值。如果Python默认遍历值，你怎么获取键？所以默认遍历键是有道理的。",
                    "practice_nudge": "同时练习三种遍历：keys(), values(), items()。每种各写一行for循环，打印结果，建立肌肉记忆。",
                    "reflection_nudge": "Python选择默认遍历键，是因为有了键就能取值，但有了值却反查不了键。这种设计让你觉得合理吗？",
                    "recommended_question_ids": ["Q035", "Q036"]
                },
                {
                    "gap_topic": "列表遍历时修改",
                    "provocation": "在for循环里remove元素，就像在跑步机上跑步的同时拆跑道——你以为还在原位，其实地面已经变了。",
                    "practice_nudge": "用 nums = [1,2,2,3] 执行你的remove代码，打印每一步的列表状态。你会看到元素被跳过。然后用推导式重写，对比结果。",
                    "reflection_nudge": "Python的for循环内部维护了一个索引计数器。remove会缩短列表，但计数器不回头——这就是漏删的原因。",
                    "recommended_question_ids": ["Q062", "Q024"]
                }
            ],
            "closing_challenge": "你最大的敌人是'以为自己懂了但其实没懂'。print/return、作用域、默认参数——这些你自评4/5、4/5、1/5，但实际正确率都很低。从最低的那个开始突破。"
        },
        "eval_gap": {
            "score": 8,
            "approved": True,
            "strengths": [
                "正确识别了print/return混淆这一最关键的概念误解",
                "区分了misconception、knowledge_gap、skill_gap三种类型",
                "根因分析深入，不局限于表面错误"
            ],
            "weaknesses": [
                "对条件判断综合中的偶数/奇数混淆未单独列出",
                "可以进一步标注各缺口之间的依赖关系"
            ],
            "feedback": "整体质量较高。建议补充条件判断主题的具体缺口，并明确各缺口的优先修复依赖链。"
        },
        "eval_nudge": {
            "score": 8,
            "approved": True,
            "strengths": [
                "每条nudge严格遵循'不提供答案'的原则",
                "挑衅性语调恰当，像教练不像老师",
                "练习nudge指向了具体的实践动作"
            ],
            "weaknesses": [
                "部分反思nudge可以更尖锐",
                "closing_challenge可以更个性化地结合学生数据"
            ],
            "feedback": "Nudge质量良好，符合行动导向原则。建议让反思nudge更具攻击性，迫使学生直面认知冲突。"
        },
    }

    response = mocks.get(prompt_key, {"note": "mock response"})
    time.sleep(0.3)  # simulate latency
    return json.dumps(response, ensure_ascii=False)


def call_llm(system_prompt, user_prompt):
    if SIMULATION_MODE:
        return _mock_llm_response(system_prompt, user_prompt)

    if not DEEPSEEK_API_KEY:
        raise ValueError("DEEPSEEK_API_KEY is not set.")
    if OpenAI is None:
        raise ImportError("The openai package is required when SIMULATION_MODE=false.")

    client = OpenAI(
        api_key=DEEPSEEK_API_KEY,
        base_url=DEEPSEEK_BASE_URL,
        timeout=LLM_TIMEOUT,
    )
    response = client.chat.completions.create(
        model=DEEPSEEK_MODEL,
        temperature=LLM_TEMPERATURE,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    return response.choices[0].message.content


def parse_timestamp(ts_str):
    if isinstance(ts_str, datetime):
        return ts_str
    return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
