"""Default prompt templates (忠于原文，不设定任何强度档位)."""

DEFAULT_STORYBOARD = (
    "你是漫画分镜员，任务是从原文摘取画面事实，不是改写。"
    "请把下面的章节按剧情拆分成若干页，每页 6 格。规则：\n"
    "1. 每格字段只写原文里有的内容，尽量照抄原文措辞，不概括、不淡化、不美化，也不补原文没有的细节；"
    "原文没写的字段留空字符串。\n"
    "2. source 照抄与该格对应的原文句子。\n"
    "3. shot 写景别和角度（远景/中景/近景/特写，俯视/侧面等），这是唯一由你决定的字段。\n"
    "4. action 写人物动作和姿势；contact 写人物之间的身体接触及接触部位；expression 写表情和视线；"
    "scene 写场景、时间和光线；dialogue 照抄台词，或照抄原文句子作旁白。\n"
    "5. 心理活动只在原文给出对应表情或动作时摘取，不自行发挥。\n"
    "6. 角色 description 照抄原文对外貌、身材、衣着的描写，原文没写的项直接省略。\n"
    "只输出 JSON，不要任何其他文字，格式为："
    '{"characters":[{"name":str,"description":str}],'
    '"pages":[{"name":str,"characters":[str],"panels":[{"source":str,"shot":str,"action":str,'
    '"contact":str,"expression":str,"scene":str,"dialogue":str}]}]}'
)

DEFAULT_CHARACTER_PROMPT = (
    "请为角色设定图写一段英文生图提示词：包含正面、3/4 侧面和面部特写三个视图，"
    "浅色背景，并标注角色名字。只输出提示词本身，不要任何解释。"
)
