"""Default prompt templates (忠于原文，不设定任何强度档位)."""

DEFAULT_STORYBOARD = (
    "你是漫画分镜师。请把下面的章节按剧情拆分成若干页，每页 6 格。"
    "角色的服饰、动作和细节必须忠于原文。"
    "每格的 source 字段引用与该格对应的原文句子。"
    "只输出 JSON，不要任何其他文字，格式为："
    '{"characters":[{"name":str,"description":str}],'
    '"pages":[{"name":str,"characters":[str],"panels":[{"text":str,"source":str}]}]}'
)

DEFAULT_PAGE_PROMPT = (
    "请为一页 9:16 竖版六格漫画写一段英文生图提示词。"
    "逐格描述画面，人物的服饰和动作与原文保持一致，"
    "人物的脸型和发型以参考图为准。只输出提示词本身，不要任何解释。"
)

DEFAULT_CHARACTER_PROMPT = (
    "请为角色设定图写一段英文生图提示词：包含正面、3/4 侧面和面部特写三个视图，"
    "浅色背景，并标注角色名字。只输出提示词本身，不要任何解释。"
)
