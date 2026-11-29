#!/usr/bin/env python3
"""擴充種子詞庫、aliases、culture 邊，並重建 target_candidates.json。"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "hidden-words"

# 額外港式／日常詞（書面為主；口語另標）
EXTRA_WORDS = [
    # 飲食
    ("雲吞", "名詞", "港式雲吞麵常見餡料小食", True, "written"),
    ("燒鵝", "名詞", "粵式燒臘鵝肉", True, "written"),
    ("叉燒", "名詞", "粵式蜜汁豬肉燒臘", True, "written"),
    ("白切雞", "名詞", "粵式清蒸或水浸雞肉", True, "written"),
    ("豉油雞", "名詞", "粵式豉油浸煮雞肉", True, "written"),
    ("煲仔飯", "名詞", "瓦煲煮的港式飯", True, "written"),
    ("粥", "名詞", "米煮成的稀飯", True, "written"),
    ("皮蛋瘦肉粥", "名詞", "港式經典粥品", True, "written"),
    ("油炸鬼", "名詞", "油條的港式叫法", False, "colloquial"),
    ("炸兩", "名詞", "腸粉捲油條", True, "written"),
    ("蘿蔔糕", "名詞", "粵式年糕類點心", True, "written"),
    ("馬拉糕", "名詞", "港式蒸蛋糕", True, "written"),
    ("蛋散", "名詞", "傳統油炸甜食", True, "written"),
    ("老婆餅", "名詞", "港式酥餅", True, "written"),
    ("雞尾包", "名詞", "港式甜麵包", True, "written"),
    ("餐蛋治", "名詞", "茶餐廳火腿蛋三文治", False, "colloquial"),
    ("常餐", "名詞", "茶餐廳套餐", True, "written"),
    ("凍檸茶", "名詞", "冰檸檬茶", True, "written"),
    ("熱檸茶", "名詞", "熱檸檬茶", True, "written"),
    ("鴛鴦奶茶", "名詞", "咖啡加奶茶", True, "written"),
    ("咖啡", "名詞", "咖啡飲品", True, "written"),
    ("豆漿", "名詞", "黃豆製飲品", True, "written"),
    ("豆腐花", "名詞", "嫩豆腐甜品", True, "written"),
    ("紅豆冰", "名詞", "港式冰品", True, "written"),
    ("綿綿冰", "名詞", "刨冰甜品", True, "written"),
    ("魚蛋粉", "名詞", "魚蛋配粉麵小食", True, "written"),
    ("車仔麵", "名詞", "港式配料麵", True, "written"),
    ("米線", "名詞", "米製細麵", True, "written"),
    ("河粉", "名詞", "寬米皮粉", True, "written"),
    ("伊麵", "名詞", "粵式煎麵", True, "written"),
    ("炒飯", "名詞", "蛋炒飯等", True, "written"),
    ("炒麵", "名詞", "乾炒或濕炒麵", True, "written"),
    ("小籠包", "名詞", "灌湯包子", True, "written"),
    ("鍋貼", "名詞", "煎餃子", True, "written"),
    ("餃子", "名詞", "餡料麵皮食品", True, "written"),
    ("拉麵", "名詞", "日本風味湯麵", True, "written"),
    ("壽喜燒", "名詞", "日式鍋物", True, "written"),
    ("串燒", "名詞", "烤肉串", True, "written"),
    ("燒賣", "名詞", "粵式點心", True, "written"),
    ("蝦餃", "名詞", "粵式蝦餡點心", True, "written"),
    ("鳳爪", "名詞", "粵式蒸雞腳點心", True, "written"),
    ("流沙包", "名詞", "鹹蛋黃奶黃包", True, "written"),
    ("奶皇包", "名詞", "奶黃餡包子", True, "written"),
    ("叉燒飯", "名詞", "叉燒配白飯", True, "written"),
    ("咖喱魚蛋", "名詞", "街頭咖喱魚蛋", True, "written"),
    ("蛋治", "名詞", "蛋三文治", False, "colloquial"),
    ("多士", "名詞", "烤麵包片", True, "written"),
    ("牛油多士", "名詞", "牛油烤麵包", True, "written"),
    # 交通地方
    ("小巴", "名詞", "香港公共小型巴士", True, "written"),
    ("專線小巴", "名詞", "固定路線小巴", True, "written"),
    ("叮叮車", "名詞", "香港電車口語", False, "colloquial"),
    ("渡輪", "名詞", "海上客運渡船", True, "written"),
    ("天星小輪", "名詞", "維港經典渡輪", True, "written"),
    ("機場快線", "名詞", "往返機場的鐵路", True, "written"),
    ("巴士站", "名詞", "巴士上下客處", True, "written"),
    ("火車站", "名詞", "鐵路車站", True, "written"),
    ("地鐵站", "名詞", "港鐵車站", True, "written"),
    ("停車場", "名詞", "泊車地方", True, "written"),
    ("隧道", "名詞", "行車或行人隧道", True, "written"),
    ("天橋", "名詞", "行人天橋", True, "written"),
    ("迴旋處", "名詞", "圓形路口", True, "written"),
    ("紅磡", "名詞", "九龍地區", True, "written"),
    ("旺角", "名詞", "九龍繁華區", True, "written"),
    ("銅鑼灣", "名詞", "港島購物區", True, "written"),
    ("中環", "名詞", "港島商業中心", True, "written"),
    ("尖沙咀", "名詞", "九龍南部旅遊區", True, "written"),
    ("深水埗", "名詞", "九龍西部地區", True, "written"),
    ("觀塘", "名詞", "九龍東部地區", True, "written"),
    ("沙田", "名詞", "新界市鎮", True, "written"),
    ("荃灣", "名詞", "新界西市鎮", True, "written"),
    ("屯門", "名詞", "新界西北市鎮", True, "written"),
    ("大埔", "名詞", "新界東北市鎮", True, "written"),
    ("元朗", "名詞", "新界西北市鎮", True, "written"),
    ("將軍澳", "名詞", "新界東市鎮", True, "written"),
    ("東涌", "名詞", "大嶼山市鎮", True, "written"),
    ("赤鱲角", "名詞", "香港國際機場所在", True, "written"),
    ("維多利亞港", "名詞", "香港海港", True, "written"),
    ("太平山", "名詞", "港島山峰名勝", True, "written"),
    ("迪士尼", "名詞", "香港迪士尼樂園", True, "written"),
    ("海洋公園", "名詞", "香港主題公園", True, "written"),
    ("濕地公園", "名詞", "香港濕地公園", True, "written"),
    ("圖書館", "名詞", "借書閱讀場所", True, "written"),
    ("博物館", "名詞", "展覧文物場所", True, "written"),
    ("體育館", "名詞", "運動場館", True, "written"),
    ("游泳池", "名詞", "游泳設施", True, "written"),
    ("球場", "名詞", "球類運動場地", True, "written"),
    ("公園長椅", "名詞", "公園座椅", True, "written"),
    # 生活用品／科技
    ("洗衣機", "名詞", "洗衣電器", True, "written"),
    ("乾衣機", "名詞", "乾衣電器", True, "written"),
    ("微波爐", "名詞", "微波加熱電器", True, "written"),
    ("電飯煲", "名詞", "煮飯電器", True, "written"),
    ("熱水壺", "名詞", "燒水壺", True, "written"),
    ("風扇", "名詞", "電風扇", True, "written"),
    ("暖爐", "名詞", "取暖器具", True, "written"),
    ("吸塵機", "名詞", "清潔吸塵電器", True, "written"),
    ("雪櫃格", "名詞", "雪櫃分隔空間", True, "written"),
    ("冷凍庫", "名詞", "急凍食物的空間", True, "written"),
    ("遙控", "名詞", "遙控器", True, "written"),
    ("充電器", "名詞", "為裝置充電", True, "written"),
    ("耳機", "名詞", "聽力裝置", True, "written"),
    ("鍵盤", "名詞", "電腦輸入裝置", True, "written"),
    ("滑鼠", "名詞", "電腦指標裝置", True, "written"),
    ("螢幕", "名詞", "顯示屏幕", True, "written"),
    ("平板電腦", "名詞", "平板裝置", True, "written"),
    ("筆記簿電腦", "名詞", "手提電腦", True, "written"),
    ("路由器", "名詞", "網絡路由設備", True, "written"),
    ("寬頻", "名詞", "寬頻上網", True, "written"),
    ("WiFi", "名詞", "無線網絡", True, "written"),
    ("應用程式", "名詞", "手機應用", True, "written"),
    ("短訊", "名詞", "文字訊息", True, "written"),
    ("電郵", "名詞", "電子郵件", True, "written"),
    # 學校工作
    ("功課", "名詞", "學生作業", True, "written"),
    ("考試", "名詞", "測驗考試", True, "written"),
    ("功課簿", "名詞", "練習簿", True, "written"),
    ("書包", "名詞", "學生背囊", True, "written"),
    ("粉筆", "名詞", "黑板書寫工具", True, "written"),
    ("白板", "名詞", "教學白板", True, "written"),
    ("會議室", "名詞", "開會房間", True, "written"),
    ("辦公室", "名詞", "工作辦公地方", True, "written"),
    ("工資", "名詞", "薪酬", True, "written"),
    ("加班", "動詞", "超時工作", True, "written"),
    ("放假", "動詞", "休假", True, "written"),
    ("出差", "動詞", "因公外出", True, "written"),
    # 自然天氣
    ("颱風", "名詞", "熱帶氣旋", True, "written"),
    ("暴雨", "名詞", "大雨", True, "written"),
    ("打風", "動詞", "颱風來襲口語", False, "colloquial"),
    ("掛波", "動詞", "懸掛風球口語", False, "colloquial"),
    ("潮濕", "形容詞", "濕度高", True, "written"),
    ("酷熱", "形容詞", "非常炎熱", True, "written"),
    ("寒冷", "形容詞", "天氣冷", True, "written"),
    ("霧", "名詞", "能見度低的水汽", True, "written"),
    ("彩虹", "名詞", "雨後光譜弧", True, "written"),
    ("星星", "名詞", "夜空星體", True, "written"),
    ("雲", "名詞", "天空雲層", True, "written"),
    ("風", "名詞", "空氣流動", True, "written"),
    ("雨", "名詞", "降水", True, "written"),
    ("雪", "名詞", "降雪", True, "written"),
    # 身體／醫療（書面）
    ("診所", "名詞", "門診醫療處", True, "written"),
    ("急症室", "名詞", "醫院急診", True, "written"),
    ("藥房", "名詞", "售藥地方", True, "written"),
    ("藥", "名詞", "藥物", True, "written"),
    ("口罩", "名詞", "防護口罩", True, "written"),
    ("體溫", "名詞", "身體溫度", True, "written"),
    ("發燒", "動詞", "體溫升高", True, "written"),
    ("咳嗽", "動詞", "咳", True, "written"),
    ("頭痛", "名詞", "頭部疼痛", True, "written"),
    # 購物金錢
    ("價錢", "名詞", "價格", True, "written"),
    ("折扣", "名詞", "減價", True, "written"),
    ("優惠", "名詞", "特惠", True, "written"),
    ("收據", "名詞", "消費憑證", True, "written"),
    ("發票", "名詞", "交易單據", True, "written"),
    ("找續", "名詞", "找錢口語寫法", False, "colloquial"),
    ("銀碼", "名詞", "金額", True, "written"),
    ("金幣", "名詞", "金屬貨幣", True, "written"),
    ("紙幣", "名詞", "紙鈔", True, "written"),
    ("自動櫃員機", "名詞", "提款機", True, "written"),
    ("支票", "名詞", "銀行支票", True, "written"),
    # 娛樂
    ("戲院", "名詞", "電影院", True, "written"),
    ("電影", "名詞", "影片", True, "written"),
    ("演唱會", "名詞", "現場歌唱表演", True, "written"),
    ("音樂會", "名詞", "音樂表演", True, "written"),
    ("遊戲機", "名詞", "電子遊戲裝置", True, "written"),
    ("漫畫", "名詞", "連環圖", True, "written"),
    ("小說", "名詞", "長篇故事書", True, "written"),
    ("報紙", "名詞", "新聞紙媒", True, "written"),
    ("雜誌", "名詞", "期刊", True, "written"),
    ("電台", "名詞", "廣播電台", True, "written"),
    ("電視節目", "名詞", "電視內容", True, "written"),
    ("綜藝", "名詞", "綜藝節目", True, "written"),
    ("新聞", "名詞", "時事報道", True, "written"),
    ("天氣報告", "名詞", "天氣預報", True, "written"),
    # 衣著家居
    ("恤衫", "名詞", "襯衫港式", True, "written"),
    ("T恤", "名詞", "短袖上衣", True, "written"),
    ("牛仔褲", "名詞", "丹寧長褲", True, "written"),
    ("裙", "名詞", "裙子", True, "written"),
    ("外套", "名詞", "外衣", True, "written"),
    ("大衣", "名詞", "長外套", True, "written"),
    ("襪", "名詞", "襪子", True, "written"),
    ("鞋", "名詞", "鞋子", True, "written"),
    ("拖鞋", "名詞", "室內鞋", True, "written"),
    ("雨衣", "名詞", "防水外套", True, "written"),
    ("窗簾", "名詞", "遮光簾", True, "written"),
    ("梳化", "名詞", "沙發港式", True, "written"),
    ("茶几", "名詞", "客廳矮桌", True, "written"),
    ("衣櫃", "名詞", "存放衣物櫃", True, "written"),
    ("床褥", "名詞", "床墊", True, "written"),
    ("枕頭", "名詞", "睡枕", True, "written"),
    ("被", "名詞", "棉被", True, "written"),
    ("床單", "名詞", "床上用品", True, "written"),
    # 動物植物食物
    ("狗", "名詞", "犬隻", True, "written"),
    ("貓", "名詞", "貓科寵物", True, "written"),
    ("魚", "名詞", "魚類", True, "written"),
    ("鳥", "名詞", "雀鳥", True, "written"),
    ("雞", "名詞", "家禽雞", True, "written"),
    ("鴨", "名詞", "家禽鴨", True, "written"),
    ("豬", "名詞", "家畜豬", True, "written"),
    ("牛", "名詞", "家畜牛", True, "written"),
    ("菜", "名詞", "蔬菜", True, "written"),
    ("米", "名詞", "稻米", True, "written"),
    ("麵粉", "名詞", "小麥粉", True, "written"),
    ("鹽", "名詞", "食鹽", True, "written"),
    ("糖", "名詞", "砂糖", True, "written"),
    ("油", "名詞", "食用油", True, "written"),
    ("豉油", "名詞", "醬油港式", True, "written"),
    ("醋", "名詞", "食醋", True, "written"),
    ("辣椒", "名詞", "辛辣蔬果", True, "written"),
    ("蒜頭", "名詞", "大蒜", True, "written"),
    ("薑", "名詞", "生薑", True, "written"),
    ("蔥", "名詞", "青蔥", True, "written"),
    ("橙", "名詞", "橙類水果", True, "written"),
    ("橙汁", "名詞", "橙果汁", True, "written"),
    ("葡萄", "名詞", "葡萄水果", True, "written"),
    ("提子", "名詞", "葡萄港式", True, "written"),
    ("梨", "名詞", "梨子", True, "written"),
    ("桃", "名詞", "桃子", True, "written"),
    ("木瓜", "名詞", "熱帶水果", True, "written"),
    ("菠蘿", "名詞", "鳳梨港式", True, "written"),
    ("椰子", "名詞", "椰果", True, "written"),
    ("檸檬", "名詞", "酸味柑橘", True, "written"),
    # 動作書面
    ("購物", "動詞", "買東西", True, "written"),
    ("烹飪", "動詞", "煮食", True, "written"),
    ("清潔", "動詞", "打掃清潔", True, "written"),
    ("運動", "動詞", "體育活動", True, "written"),
    ("跑步", "動詞", "慢跑或快跑", True, "written"),
    ("游泳", "動詞", "在水中游", True, "written"),
    ("閱讀", "動詞", "看書閱讀", True, "written"),
    ("寫作", "動詞", "書寫創作", True, "written"),
    ("開會", "動詞", "舉行會議", True, "written"),
    ("旅行", "動詞", "出外旅遊", True, "written"),
    ("搬家", "動詞", "遷居", True, "written"),
    ("裝修", "動詞", "室內裝修", True, "written"),
    ("排隊", "動詞", "輪候", True, "written"),
    ("預約", "動詞", "預訂時間", True, "written"),
    ("取消", "動詞", "撤銷", True, "written"),
    ("付款", "動詞", "支付金錢", True, "written"),
    ("收款", "動詞", "收取款項", True, "written"),
    ("運送", "動詞", "送貨運送", True, "written"),
    ("送遞", "動詞", "派送", True, "written"),
    ("回收", "動詞", "資源回收", True, "written"),
]

# 額外 aliases：alias -> canonical
EXTRA_ALIASES = [
    ("油條", "油炸鬼"),
    ("三文治", "餐蛋治"),
    ("檸檬茶", "凍檸茶"),
    ("手提電腦", "筆記簿電腦"),
    ("筆電", "筆記簿電腦"),
    ("平板", "平板電腦"),
    ("提款機", "自動櫃員機"),
    ("ATM", "自動櫃員機"),
    ("電影院", "戲院"),
    ("沙發", "梳化"),
    ("襯衫", "恤衫"),
    ("葡萄乾", "提子"),
    ("鳳梨", "菠蘿"),
    ("醬油", "豉油"),
    ("電鍋", "電飯煲"),
    ("筆記本", "筆記簿電腦"),
    ("電郵地址", "電郵"),
    ("短訊訊息", "短訊"),
    ("Apps", "應用程式"),
    ("app", "應用程式"),
    ("wifi", "WiFi"),
    ("無線網絡", "WiFi"),
    ("急診", "急症室"),
    ("藥局", "藥房"),
    ("薪酬", "工資"),
    ("休假", "放假"),
    ("颱風訊號", "颱風"),
    ("風球", "掛波"),
    ("買嘢", "購物"),
    ("煮食", "烹飪"),
    ("打掃", "清潔"),
    ("旅遊", "旅行"),
    ("輪候", "排隊"),
    ("支付", "付款"),
    ("送貨", "運送"),
]

# 主題強關聯邊（≥0.95）：提示可達停關門檻
# from,to,score — 雙向
CLUSTER_EDGES = [
    # 茶餐廳圈
    ("茶餐廳", "冰室", 0.96),
    ("茶餐廳", "奶茶", 0.97),
    ("茶餐廳", "絲襪奶茶", 0.97),
    ("茶餐廳", "菠蘿油", 0.97),
    ("茶餐廳", "菠蘿包", 0.95),
    ("茶餐廳", "西多士", 0.96),
    ("茶餐廳", "鴛鴦", 0.96),
    ("茶餐廳", "凍檸茶", 0.95),
    ("茶餐廳", "熱檸茶", 0.95),
    ("茶餐廳", "常餐", 0.95),
    ("茶餐廳", "伙記", 0.95),
    ("茶餐廳", "埋單", 0.95),
    ("茶餐廳", "多士", 0.95),
    ("茶餐廳", "牛油多士", 0.95),
    ("茶餐廳", "咖啡", 0.95),
    ("奶茶", "絲襪奶茶", 0.98),
    ("奶茶", "鴛鴦", 0.96),
    ("菠蘿油", "菠蘿包", 0.96),
    ("菠蘿油", "牛油", 0.95),
    # 雪櫃／家電
    ("雪櫃", "冷凍庫", 0.96),
    ("雪櫃", "冷氣", 0.95),
    ("雪櫃", "洗衣機", 0.95),
    ("雪櫃", "微波爐", 0.95),
    ("雪櫃", "電飯煲", 0.95),
    ("雪櫃", "廚房", 0.95),
    ("冷氣", "風扇", 0.95),
    ("冷氣", "暖爐", 0.95),
    # 交通
    ("地鐵", "港鐵", 0.98),
    ("地鐵", "地鐵站", 0.97),
    ("巴士", "小巴", 0.96),
    ("巴士", "巴士站", 0.96),
    ("的士", "司機", 0.95),
    ("電車", "叮叮車", 0.97),
    ("渡輪", "天星小輪", 0.97),
    ("機場", "機場快線", 0.96),
    ("機場", "飛機", 0.96),
    ("八達通", "地鐵", 0.95),
    ("八達通", "巴士", 0.95),
    # 點心飲食
    ("點心", "蝦餃", 0.97),
    ("點心", "燒賣", 0.97),
    ("點心", "鳳爪", 0.96),
    ("點心", "腸粉", 0.96),
    ("點心", "叉燒包", 0.96),
    ("點心", "飲茶", 0.97),
    ("飲茶", "茶樓", 0.96),
    ("魚蛋", "魚蛋粉", 0.97),
    ("魚蛋", "咖喱魚蛋", 0.97),
    ("車仔麵", "魚蛋", 0.95),
    # 通訊科技
    ("手機", "電話", 0.96),
    ("手機", "短訊", 0.95),
    ("手機", "應用程式", 0.95),
    ("電腦", "鍵盤", 0.95),
    ("電腦", "螢幕", 0.95),
    ("電腦", "筆記簿電腦", 0.97),
    ("WiFi", "寬頻", 0.96),
    ("WiFi", "路由器", 0.95),
]


def load_words():
    path = DATA / "seed_words.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def main() -> int:
    rows = load_words()
    existing = {r["canonical_word"].strip() for r in rows}
    # keep register map for candidates
    register = {}
    for r in rows:
        w = r["canonical_word"].strip()
        # infer from earlier flags / colloquial list later
        register[w] = "written"

    next_id = max(int(r["word_id"]) for r in rows) + 1
    added = 0
    for word, pos, definition, is_cand, reg in EXTRA_WORDS:
        if word in existing:
            register[word] = reg
            continue
        rows.append(
            {
                "word_id": str(next_id),
                "canonical_word": word,
                "pos": pos,
                "definition": definition,
                "is_target_candidate": "TRUE" if is_cand else "FALSE",
            }
        )
        register[word] = reg
        existing.add(word)
        next_id += 1
        added += 1

    # ensure 茶樓 exists for edge
    if "茶樓" not in existing:
        rows.append(
            {
                "word_id": str(next_id),
                "canonical_word": "茶樓",
                "pos": "名詞",
                "definition": "粵式飲茶點心的酒樓",
                "is_target_candidate": "TRUE",
            }
        )
        register["茶樓"] = "written"
        existing.add("茶樓")
        next_id += 1
        added += 1

    with (DATA / "seed_words.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "word_id",
                "canonical_word",
                "pos",
                "definition",
                "is_target_candidate",
            ],
        )
        w.writeheader()
        w.writerows(rows)

    word_to_id = {r["canonical_word"].strip(): int(r["word_id"]) for r in rows}

    # aliases
    alias_path = DATA / "seed_aliases.csv"
    with alias_path.open(encoding="utf-8-sig", newline="") as f:
        aliases = list(csv.DictReader(f))
    have = {a["alias_word"].strip() for a in aliases}
    for alias, canonical in EXTRA_ALIASES:
        if alias in have or alias in word_to_id:
            # if alias is itself a main word, skip duplicate PK conflict later
            if alias in have:
                continue
        wid = word_to_id.get(canonical)
        if wid is None:
            continue
        if alias in word_to_id:
            continue
        aliases.append({"alias_word": alias, "word_id": str(wid)})
        have.add(alias)

    with alias_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["alias_word", "word_id"])
        w.writeheader()
        w.writerows(aliases)

    # culture links
    cult_path = DATA / "seed_culture_links.csv"
    with cult_path.open(encoding="utf-8-sig", newline="") as f:
        cult = list(csv.DictReader(f))
    pair = {(c["from_word"].strip(), c["to_word"].strip()) for c in cult}
    for a, b, score in CLUSTER_EDGES:
        if a not in word_to_id or b not in word_to_id:
            continue
        if (a, b) in pair:
            continue
        cult.append(
            {
                "from_word": a,
                "to_word": b,
                "score": str(score),
                "tag": "hk_cluster",
                "bidirectional": "1",
                "note": f"主題強關聯：{a}↔{b}",
            }
        )
        pair.add((a, b))

    with cult_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "from_word",
                "to_word",
                "score",
                "tag",
                "bidirectional",
                "note",
            ],
        )
        w.writeheader()
        w.writerows(cult)

    # colloquial set for candidates
    COLLOQUIAL = {
        "埋單",
        "伙記",
        "打機",
        "屋企",
        "返工",
        "放工",
        "傾偈",
        "嘢食",
        "着數",
        "執笠",
        "屈機",
        "水魚",
        "擦鞋",
        "放飛機",
        "拍拖",
        "煲劇",
        "公仔麵",
        "西多士",
        "油炸鬼",
        "餐蛋治",
        "蛋治",
        "叮叮車",
        "打風",
        "掛波",
        "找續",
    }
    EXCLUDE = {"波", "乳房", "胸部", "波波", "蜜瓜"}
    cands = []
    for r in rows:
        w = r["canonical_word"].strip()
        if w in EXCLUDE:
            continue
        if str(r.get("is_target_candidate", "")).upper() not in {"TRUE", "1", "YES"}:
            continue
        if not (2 <= len(w) <= 4 or w in {"維多利亞港", "筆記簿電腦", "自動櫃員機", "天氣報告", "皮蛋瘦肉粥"}):
            # allow some longer HK names as written targets
            if len(w) > 6:
                continue
        reg = "colloquial" if w in COLLOQUIAL or register.get(w) == "colloquial" else "written"
        cands.append(
            {
                "word": w,
                "pos": r.get("pos", ""),
                "definition": (r.get("definition") or "")[:48],
                "register": reg,
            }
        )

    payload = {
        "version": 3,
        "policy": "hk_written_default",
        "description": "擴充詞庫後候選；written 預設作謎底",
        "candidates": cands,
    }
    (DATA / "target_candidates.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"words={len(rows)} (+{added}) aliases={len(aliases)} culture={len(cult)} candidates={len(cands)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
