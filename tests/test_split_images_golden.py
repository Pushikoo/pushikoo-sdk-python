import pytest

from pushikoo_sdk.markdown import Image, Text, escape, split_images


def image(file_id: str) -> Image:
    return Image(f"https://pushikoo.evative7.host/file/{file_id}", "")


# Real flowitem.content bodies from the read-only 0.x database copy. The legacy template
# tail (author/time/region/source URL) is deliberately excluded. Copied from
# pushikoo-pusher-onebot b643acf.
GOLDEN = {
    "6765": [
        Text("12月17日闪断更新公告\n\n"),
        Text(
            "感谢您对《明日方舟》的关注与支持。《明日方舟》计划将于2026年12月17日18:00 ~ "
            "18:10期间进行服务器闪断更新。届时将造成玩家强制掉线，无法登录等问题。为确保您的游戏内账号数据正常，请在本次闪断更新时提前结束关卡。"
            "本次更新给各位玩家带来的不便，敬请谅解！\n"
        ),
        Text("\n"),
        Text("闪断更新时间：\n"),
        Text("2026年12月17日18:00 ~ 18:10 期间\n"),
        Text("\n"),
        Text("更新内容：\n"),
        Text(
            "◆修复SideStory「未许之地」活动关卡中，特定情况下“可浮空区块”上浮或下沉时，区块上的干员会异常消失的问题\n"
        ),
        Text(
            "◆修复SideStory「未许之地」活动关卡中，敌人【热气球】、【强力热气球】受到的灼燃损伤爆发效果异常的问题\n"
        ),
        Text("\n"),
        Text("\n"),
        Text("闪断补偿：合成玉*200\n"),
        Text("补偿范围：2026年12月17日18:00更新前所有注册并创建角色的玩家\n"),
        Text("\n"),
        Text(
            "*本次维护不排除延迟开启的可能，如若延迟则请关注官方发布的具体开服时间*\n"
        ),
        Text("\n"),
        Text("【明日方舟】运营组\n"),
        Text("2026年12月17日\n"),
        image("a700e664-7f82-4cd3-b30d-4645dd097acc"),
    ],
    "Rwx4newQF": [
        Text(
            "#明日方舟# #APEX-TOYS# #Cuties系列# #转发抽奖#\n"
            "〓明日方舟 Cuties系列Q版手办 伊芙利特&缪尔赛思 预售开启!〓\n  \n"
            "关注@明日方舟Arknights @明日方舟朝陇山 并转发本微博，兔兔将会通过@微博抽奖平台 "
            "抽取2位博士赠送本次预售的手办「伊芙利特、缪尔赛思」随机1款。\n"
            "※ 赠品为预售产品，将会在商品实际到货时送出。\n"
            "※ 抽奖结果将会在2027.01.18公布。\n制作：@APEX-TOYS\n   \n"
            "产品名称：明日方舟 Cuties系列Q版手办 伊芙利特\n"
            "                 明日方舟 Cuties系列Q版手办 缪尔赛思\n"
            "官方定价：138元/款\n预售日期：2026年12月21日-2027年2月22日\n"
            "预计出货：2027年10月\n产品规格：伊芙利特 高约11cm（到人物顶，含地台）\n"
            "                 缪尔赛思 高约10cm（到人物顶，含地台）\n\n"
            "定金拍下后将在48小时内虚拟发货，确认收货视为预定成功。\n"
        ),
        *[
            image(file_id)
            for file_id in (
                "843500aa-82e9-4475-b8c0-75ecda5a1615",
                "24d44524-6c21-4086-a4ce-a5bd0e44036c",
                "e9b90aa1-f210-440f-813f-a5a53074011e",
                "84f18d5d-f613-42da-99b7-55cb43e4cf40",
                "fdb5c6ea-6f40-4021-bc61-54b544168c18",
                "68f77bb3-f38a-4d90-9830-30fa05cc6ef2",
                "c28f2b5b-05e5-491b-a59e-07641bbdd3ef",
                "02b2e47b-c506-4752-9d95-4790c6e73b8f",
                "7836f97e-a8db-4bcf-8b5d-958423186c8c",
            )
        ],
    ],
    "Rwx4mE0lI": [
        Text(
            "▼打灰？ING！▼ EP20\n我要吃！\n\n"
            "关注 @明日方舟终末地 @明日方舟终末地山团团  并转发本微博，团团将会通过@微博抽奖平台 "
            "随机抽取3位管理员，每人赠送【白名单凭证3.0（随机一抽） 一件】！\n"
            "抽奖结果将会在2026.12.25公布~\n\n"
            "友情提示：本条内容纯属娱乐，与本篇没有任何关系。一切官方剧情，请以游戏内实际体验为准！\n"
            "#山团团日常记事##明日方舟终末地##山团团##打灰？ING！#\n"
        ),
        image("6acb8df4-3809-45a3-b7c5-3605913f9038"),
    ],
    "Rwx4ndrIb": [
        Text(
            "年底了，正是摆烂的好时间……（精神状态良好版）\n#龙泡泡和山团团##泡泡团团表情包# ​​​\n"
        ),
        *[
            image(file_id)
            for file_id in (
                "114a22a2-c73f-4b54-924e-46a8777df90b",
                "ef157e44-dcbb-40bc-907b-d3409bdddd27",
                "057b4d51-1310-4db1-be70-e007abe64a98",
                "fd210824-39f1-4ce3-893b-f7aa73b69ae1",
            )
        ],
    ],
}


def markdown(parts):
    return "".join(
        escape(part.text) if isinstance(part, Text) else f"![]({part.src})"
        for part in parts
    )


def joined_text(parts):
    return "".join(part.text for part in parts if isinstance(part, Text))


def image_sources(parts):
    return [part.src for part in parts if isinstance(part, Image)]


@pytest.mark.parametrize(("source_id", "parts"), GOLDEN.items())
def test_split_images_matches_legacy_flowitem(source_id, parts):
    actual = split_images(markdown(parts))
    assert joined_text(actual) == joined_text(parts), source_id
    assert image_sources(actual) == image_sources(parts), source_id


def test_split_images_keeps_horizontal_rule_and_spacing():
    actual = joined_text(split_images("before\n\n---\n\nafter"))
    assert actual == "before\n\n---\n\nafter"
