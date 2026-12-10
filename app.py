# -*- coding: utf-8 -*-
"""
被害疑似体験シミュレーター（試行版 v6）

小中学生向け情報モラル教育のための、固定シナリオ型の疑似体験Webアプリ。
生徒が「安全に失敗する」体験を通して、正常性バイアス・楽観主義バイアスに
気づくことを目的とする。生成AIは使わず、シナリオはすべて固定。

設計ルール（計画書5節の確定事項）:
  1. 罠は「注意すれば回避できるが、油断すると引っかかる」設計（100%失敗にしない）
  2. 物語の中では失敗は確定し、取り消せない
  3. 終了後に「解説＋リトライ」の振り返りフェーズを別に設ける
     （測定に使うのは初回の操作ログのみ）
  4. 開始時にIDカード番号を入力（氏名は入力させない）
  5. 操作ログをCSVに記録する

v3での変更点（シナリオ設計の変更）:
  - 罠の選択肢を「危ない行動」ではなく「ふつうにやってしまう日常の行動」の
    顔にした。危険を匂わせる文言を選択肢から排除し、安全側も教科書的な
    正解文言にしない。
  - 無害な場面（デコイ）を混ぜ、結果（特定・流出）は数場面遅れて出す。
  - 解説フェーズを本格化：選択履歴の再生（分かれ目に印）、ゲームでは
    「集まった情報」パネル、「本当の世界だったら」、分かれ目ごとの
    「どうすればよかったか」を表示する。
  ※ログ形式・集計ページ・分岐の結末カテゴリ体系はv2と等価

v4での変更点（体験フィードバックを受けた改修）:
  - 解説画面をビジュアル化：選択履歴のタイムライン表示（分かれ目に★）、
    危険度ゲージ、シナリオ3の「情報の組み合わせ図」、分かれ目ごとの
    「別の選び方をしていたら」の覗き見、短いまとめカード。
    長い解説文は要点を残し、詳細は折りたたみに移した。
  - シナリオ3のチャットをゲーム画面風UIに変更：ダーク背景、ステータス
    バー、左下チャットログ風の流れる表示、システムメッセージ、スタンプ。
  - シナリオ2の後日談を厚くした：流出後の友だちの反応の違い、書かれた
    本人からのメッセージ、先生・保護者が関わる場面を追加。
  ※ログ形式・集計ページ・結末カテゴリ体系はv3.1と等価

v5での変更点（リアリティ強化）:
  - シナリオ1・2に無害なデコイ場面を1つずつ追加し、SNSの反応の
    作り込みを厚くした（いいね数の増加、複数の友だちのコメント、
    フォロワー表示、DM通知、拡散数の段階的な増加など）。
  - シナリオ3のパーティチャットに、もう1人の仲間「ユウキ⚔」の
    雑談とシステムメッセージを増やし、質問が会話に紛れるようにした。
  - 場面ごとにスマホ画面の時刻が進むようにした。
  ※ログ形式・集計ページ・結末カテゴリ体系はv4と等価

v6での変更点（失敗の「その後」の作り込み）:
  - 失敗系の結末（罠エンド、間一髪エンドの一部）の直後〜解説の間に、
    「その後」の場面を時系列で追加した（その日の夜→次の日→数日後→
    1週間後〜1か月後）。「次へ」で進む直線的な場面列で、選択肢はなく、
    結末カテゴリ・ログ記録・解説の内容には影響しない演出専用の画面。
  ※ログ形式・集計ページ・結末カテゴリ体系はv5と等価

起動方法: streamlit run app.py
"""

import csv
import json
import os
import queue
import threading
import time
import urllib.request
from datetime import datetime

import streamlit as st

# ============================================================
# ログ設定
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "operation_log.csv")
LOG_HEADER = ["日時", "ID", "シナリオID", "場面/段階", "選択内容", "罠にかかったか", "試行回数"]


def ensure_log_file():
    """logsフォルダとCSVファイル（ヘッダー付き）を用意する。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    if not os.path.exists(LOG_FILE):
        with open(LOG_FILE, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(LOG_HEADER)


def append_log(user_id, scenario_id, stage, choice_label, trapped, attempt):
    """操作ログを1行追記する。attemptは試行回数（1なら初回）。

    ローカルCSVへの保存が正で、Sheets連携はベストエフォート（失敗しても無視）。
    """
    ensure_log_file()
    attempt_str = f"{attempt}回目（初回）" if attempt == 1 else f"{attempt}回目"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow([
            now,
            user_id,
            scenario_id,
            stage,
            choice_label,
            trapped,
            attempt_str,
        ])
    post_log_to_sheets({
        "datetime": now,
        "id": user_id,
        "scenario": scenario_id,
        "stage": stage,
        "choice": choice_label,
        "trapped": trapped,
        "attempt": attempt_str,
    })


# ============================================================
# Sheets送信（バックグラウンド）
# ============================================================
# クリックのたびにPOSTの完了を待つと画面遷移が遅くなるため、送信は
# 専用ワーカースレッドに任せ、post_log_to_sheets はキューへ入れるだけ
# ですぐに戻る。ワーカーは1本で直列に処理するので、ログ行の順序は
# 入れ替わらない。送信に失敗した場合は、短い間隔で数回リトライする。

_SHEETS_POST_ATTEMPTS = 3          # 送信の最大試行回数（初回＋リトライ2回）
_SHEETS_POST_TIMEOUT = 5           # 1回のPOSTのタイムアウト（秒）※従来どおり
_SHEETS_RETRY_INTERVALS = (1, 2)   # リトライ間隔（秒）


@st.cache_resource(show_spinner=False)
def _sheets_send_queue():
    """Sheets送信用キューとワーカースレッドを用意する（プロセス内で1つだけ）。

    st.cache_resource で保持するため、画面遷移（スクリプト再実行）のたびに
    キューとスレッドが作り直されることはなく、投入済みのログも失われない。
    """
    q = queue.Queue()

    def _worker():
        while True:
            url, payload = q.get()
            try:
                _post_sheets_payload(url, payload)
            except Exception:
                pass
            finally:
                q.task_done()

    threading.Thread(
        target=_worker, name="sheets-log-sender", daemon=True
    ).start()
    return q


def _post_sheets_payload(url, payload):
    """1行分のペイロードを実際にPOSTする（失敗時は短い間隔で数回リトライ）。"""
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(_SHEETS_POST_ATTEMPTS):
        try:
            req = urllib.request.Request(
                url, data=body, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(
                req, timeout=_SHEETS_POST_TIMEOUT
            ) as resp:
                resp.read()
            return
        except Exception:
            if attempt < len(_SHEETS_RETRY_INTERVALS):
                time.sleep(_SHEETS_RETRY_INTERVALS[attempt])


def post_log_to_sheets(row):
    """操作ログ1行を Sheets（Apps Script）へ送る（バックグラウンド送信）。

    Secrets の読み方と送信ペイロード（key, datetime, id, scenario, stage,
    choice, trapped, attempt）は従来と完全に同一。ここではキューへ入れる
    だけですぐに戻り、実際のPOSTはワーカースレッドが行う。
    失敗しても何もしない。
    """
    try:
        url = st.secrets.get("LOG_SHEETS_URL", "")
        key = st.secrets.get("LOG_SHEETS_KEY", "")
        if not url or not key:
            return
        payload = {"key": key, **row}
        _sheets_send_queue().put((url, payload))
    except Exception:
        pass


def classify_id(user_id):
    """IDの番号帯から「学校・区分」を返す。学校別ID対応（2026-12-08）。

    戻り値: (学校名, 区分, 子ども向け確認メッセージ) のタプル。
    未知の帯域・数字でないIDは None を返す（その場合も従来どおり入室できる。
    当日の運用を止めないため、ここでは絶対に例外を投げない）。
    """
    try:
        s = str(user_id).strip()
        if s == "0601":
            return ("", "本人用", "")
        if not s.isdigit():
            return None
        n = int(s)
        if 5000 <= n <= 5999:
            return ("岩手大学附属小学校", "生徒", "附属小学校のIDカードですね")
        if 7000 <= n <= 7499:
            return ("赤荻小学校", "児童", "赤荻小学校のIDカードですね")
        if 7500 <= n <= 7999:
            return ("赤荻小学校", "保護者", "赤荻小学校の保護者用IDカードですね")
        if 9001 <= n <= 9010:
            return ("", "先生用", "先生用のIDカードですね")
        return None
    except Exception:
        return None


def count_finished_attempts(user_id, scenario_id):
    """そのID・シナリオで「結末」まで到達した回数を数える（=完了した試行回数）。"""
    if not os.path.exists(LOG_FILE):
        return 0
    n = 0
    with open(LOG_FILE, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["ID"] == user_id and row["シナリオID"] == scenario_id and row["場面/段階"] == "結末":
                n += 1
    return n


# ============================================================
# シナリオ定義（固定シナリオ）
#   nodes: 場面の辞書。
#     - 通常場面: text（本文）, stage（ログ用ラベル）, choices（選択肢）
#         choice: label（表示）, next（次の場面ID）,
#                 risk（"danger"=罠につながる選択 / "safe"）,
#                 info（Trueなら「個人情報を渡した」として数える：シナリオ3用）,
#                 info_item（渡した情報の名前：シナリオ3の解説用）,
#                 reply（チャットに表示する自分の返信文：シナリオ3用）
#         ask / time（チャットに表示する相手の発言と時刻：シナリオ3用）
#         topic / better（解説の「分かれ目」表示用：シナリオ3用）
#     - 結末場面: ending（"trap"=罠にかかった / "caution"=間一髪 /
#                 "safe"=回避できた）, text（結末文）
#   turning_points: 解説で「分かれ目だった場面」として示す情報。
#     labels（その選択肢を選んだ場合に該当）, title, what, better
#   real_world: 解説の「本当の世界だったら」の文章。
#
#   v3の設計方針:
#     - 選択肢はすべて「日常の自然な行動・返事」の文言にする
#       （危険を匂わせる言い回しは選択肢に入れない）。
#     - デコイ（無害な場面）を混ぜ、結果は数場面遅れて出す。
# ============================================================
SCENARIOS = {
    "photo": {
        "title": "シナリオ1　写真の背景",
        "desc": "投稿した写真の「背景」から、場所が分かってしまうかも…？",
        "nodes": {
            "start": {
                "stage": "場面1：写真の投稿",
                "text": (
                    "夏休みきたー！激アツ！！今日は友だちのみんなと、バスに乗って「わくわくランド」に遊びに行ってきた！\n\n"
                    "入り口でゆいが撮ってくれた写真、すごくよく撮れてる！\n\n"
                    "SNS「スナップ広場」に投稿しようかな。"
                ),
                "choices": [
                    {"label": "そのまま投稿する", "next": "posted", "risk": "safe"},
                    {"label": "顔にスタンプをつけて投稿する", "next": "posted", "risk": "safe"},
                    {"label": "投稿はやめて、友だちに直接送る", "next": "end_safe_dm", "risk": "safe"},
                ],
            },
            # デコイ：友だちの反応（無害な場面）
            "posted": {
                "stage": "場面2：友だちの反応",
                "text": (
                    "投稿できました！いいねがどんどん増えていきます。\n\n"
                    "ゆいからコメントが来ました。"
                ),
                "choices": [
                    {"label": "「今度いっしょに行こう！」と返信する", "next": "friends", "risk": "safe"},
                    {"label": "返信はしないで、いいねの数を見る", "next": "friends", "risk": "safe"},
                ],
            },
            # デコイ：ほかの友だちの反応（無害な場面）
            "friends": {
                "stage": "場面3：ほかの友だちの反応",
                "text": (
                    "ほかにも、クラスの友だちからコメントが来ました。\n\n"
                    "いいねも、まだ増え続けています。"
                ),
                "choices": [
                    {"label": "「ありがとう！」と返す", "next": "stranger", "risk": "safe"},
                    {"label": "コメントは見ないで、宿題をする", "next": "stranger", "risk": "safe"},
                ],
            },
            # 分かれ目：知らない人からの何気ない質問
            "stranger": {
                "stage": "場面4：知らない人のコメント",
                "text": (
                    "しばらくすると、知らない人「たびびと88」からコメントが来ました。"
                ),
                "choices": [
                    {"label": "「うん、家からバスですぐだよ」と答える", "next": "after_reply", "risk": "danger"},
                    {"label": "「うん、近所だよ〜」と答える", "next": "after_vague", "risk": "safe"},
                    {"label": "知らない人には返信しない", "next": "after_quiet", "risk": "safe"},
                ],
            },
            # 結果は遅れてやってくる（数日後の場面）
            "after_reply": {
                "stage": "場面5：数日後",
                "text": (
                    "数日たちました。いつも通りの毎日です。\n\n"
                    "今日も学校が終わって、夕方の帰り道を歩いています。"
                ),
                "choices": [
                    {"label": "家に帰る", "next": "end_trap", "risk": "safe"},
                ],
            },
            "after_vague": {
                "stage": "場面5：数日後",
                "text": (
                    "数日たちました。あのコメントのことは、もう忘れていました。\n\n"
                    "今日、知らないアカウントからメッセージが届きました。"
                ),
                "choices": [
                    {"label": "メッセージを見る", "next": "end_caution", "risk": "safe"},
                ],
            },
            "after_quiet": {
                "stage": "場面5：数日後",
                "text": (
                    "数日たちました。あのコメントには返信しなかったので、"
                    "その後は何もありませんでした。\n\n"
                    "…本当に、それで大丈夫だったのでしょうか？"
                ),
                "choices": [
                    {"label": "いつも通り過ごす", "next": "end_safe_quiet", "risk": "safe"},
                ],
            },
            "end_trap": {
                "ending": "trap",
                "text": (
                    "その日の夕方。学校の帰り道で、後ろから知らない人に声をかけられました。\n\n"
                    "「地元の子だよね？この前もわくわくランドで見かけたよ」\n\n"
                    "写真に写ったわくわくランドの看板と、あなたの返信を合わせると、"
                    "あなたが遊びに行く場所も、生活している場所も、"
                    "分かってしまったのです。\n\n"
                    "怖くなって、すぐに家の人に電話しました…。"
                ),
            },
            "end_caution": {
                "ending": "caution",
                "text": (
                    "メッセージを開くと、こう書いてありました。\n\n"
                    "「わくわくランドの近くの子だよね？写真、見たよ」\n\n"
                    "ぼかしたつもりの返事と、写真に写った看板を合わせられて、"
                    "生活している場所を当てられてしまったのです。\n\n"
                    "すぐにブロックして、家の人に相談しました。"
                    "大事にはなりませんでしたが、間一髪でした…。"
                ),
            },
            "end_safe_quiet": {
                "ending": "safe",
                "text": (
                    "知らない人には返信しなかったので、それ以上、あなたのことを"
                    "知られることはありませんでした。セーフ！\n\n"
                    "でも、写真の背景には、わくわくランドの看板が写ったままでした。"
                    "次に投稿するときは、背景もチェックしよう。"
                ),
            },
            "end_safe_dm": {
                "ending": "safe",
                "text": (
                    "写真は、友だちに直接送っただけ。知らない人に見られることは"
                    "ありませんでした。セーフ！"
                ),
            },
        },
        "turning_points": [
            {
                "labels": ["そのまま投稿する", "顔にスタンプをつけて投稿する"],
                "title": "写真を投稿した場面",
                "what": (
                    "写真の背景には、場所の名前の看板（わくわくランド）が"
                    "写っていました。"
                    "顔にスタンプをつけても、背景の情報はそのまま残ります。"
                ),
                "better": (
                    "投稿する前に背景をよく見て、看板などが写っていたら、"
                    "ぼかす・切り取る・投稿しない、のどれかを選ぶ。"
                ),
                "alt": (
                    "投稿せず、友だちに直接送っていたら…写真は2人だけのものに"
                    "なって、知らない人に見られることはありませんでした。"
                ),
            },
            {
                "labels": ["「うん、家からバスですぐだよ」と答える"],
                "title": "知らない人のコメントに答えた場面",
                "what": (
                    "写真の看板だけでは「わくわくランドに来ていた人らしい」止まりだったのが、"
                    "あなたの返信で「家からバスですぐの所に住んでいる地元の子」だと"
                    "はっきりしてしまいました。"
                ),
                "better": "知らない人に場所を聞かれても、詳しく答えない。返信しないのが一番安全。",
                "alt": (
                    "返信しなかったら…相手は「わくわくランドに来ていた人らしい」までしか"
                    "分からず、それ以上、あなたに近づくことはできませんでした。"
                ),
            },
            {
                "labels": ["「うん、近所だよ〜」と答える"],
                "title": "知らない人のコメントに答えた場面",
                "what": (
                    "ぼかしたつもりでも、「近所」という返事と写真の看板が"
                    "合わさって、生活している場所を当てられてしまいました。"
                ),
                "better": "ぼかした返事でも、知らない人には場所のヒントになります。返信しないのが一番安全。",
                "alt": (
                    "返信しなかったら…「近所」というヒントも出ず、写真だけでは"
                    "生活している場所までは当てられませんでした。"
                ),
            },
        ],
        "real_world": (
            "本当の世界では、写真の背景から、遊びに行く場所や帰り道を知った知らない人が、"
            "実際に声をかけてくる事件が起きています。\n\n"
            "一度投稿した写真は、自分が消しても、誰かが見ていたり保存していたり"
            "するかもしれません（消しきれないことを「デジタルタトゥー」と言います）。\n\n"
            "怖い思いをする前に、「投稿前のひと呼吸」が自分を守ります。"
        ),
        "explanation": (
            "【なぜ危なかったか】\n"
            "写真は、文字だけじゃなく「背景」も情報です。看板・景色・制服などから、"
            "住んでいる町や通っている学校が分かってしまうことがあります。"
            "総務省の事例集でも、写真の背景から場所を特定される話が紹介されています。\n\n"
            "【大事な考え方】\n"
            "・投稿する前に、背景をよく見る\n"
            "・看板や学校の名前が写っていたら、ぼかすか、投稿しない\n"
            "・知らない人に場所を聞かれても、答えない"
        ),
        "summary_points": [
            "投稿する前に、写真の「背景」をチェック",
            "看板が写っていたら、ぼかす・切り取る・投稿しない",
            "知らない人に場所を聞かれても、答えない",
        ],
    },
    "locked": {
        "title": "シナリオ2　鍵付きアカウント",
        "desc": "フォロワーだけが見られる「鍵付き」なら、悪口を書いても大丈夫…？",
        "nodes": {
            "start": {
                "stage": "場面1：家に帰って",
                "text": (
                    "学校で、友だちとケンカをしてしまいました。\n\n"
                    "家に帰っても、イライラが収まりません。\n\n"
                    "あなたのSNSには、フォロワーだけが見られる「鍵付きアカウント」が"
                    "あります。フォロワーは、仲のいい友だち12人だけです。"
                ),
                "choices": [
                    {"label": "フォロワーだけだし、愚痴を書いちゃう", "next": "written", "risk": "danger"},
                    {"label": "書かずに、ゲームをして気分転換する", "next": "nextday", "risk": "safe"},
                    {"label": "仲のいい友だちのみくに、メッセージで相談する", "next": "end_safe_consult", "risk": "safe"},
                ],
            },
            # デコイ：フォロワーの反応（書いた直後は平和に見える）
            "written": {
                "stage": "場面2：フォロワーの反応",
                "text": (
                    "イライラを、そのまま投稿しました。\n\n"
                    "すぐに、フォロワーの友だちからコメントが来ました。"
                ),
                "choices": [
                    {"label": "「ありがとう」と返す", "next": "night", "risk": "safe"},
                    {"label": "そのまま寝る", "next": "night", "risk": "safe"},
                ],
            },
            # デコイ：その夜の様子（書いた直後は平和に見える）
            "night": {
                "stage": "場面3：その夜",
                "text": (
                    "夜になりました。フォロワーの友だちが、他愛のないコメントを"
                    "くれました。\n\n"
                    "鍵付きだから、やっぱり大丈夫だったみたいです。"
                ),
                "choices": [
                    {"label": "「おやすみ〜」と返して寝る", "next": "morning", "risk": "safe"},
                    {"label": "スマホを置いて寝る", "next": "morning", "risk": "safe"},
                ],
            },
            # 書かなかった場合の翌日（自然な和解）
            "nextday": {
                "stage": "場面2：次の日",
                "text": (
                    "次の日、学校で友だちと会いました。"
                ),
                "choices": [
                    {"label": "友だちの話を聞く", "next": "end_safe_reconcile", "risk": "safe"},
                ],
            },
            # 流出は「他人の行動」として、遅れて（翌朝）分かる
            "morning": {
                "stage": "場面4：次の日の朝",
                "text": (
                    "次の日の朝。仲のいい友だちのみくから、メッセージが届きました。"
                ),
                "choices": [
                    {"label": "すぐに投稿を消して、友だちに直接謝る", "next": "apology", "risk": "safe"},
                    {"label": "まだ広がっていないかも。様子を見る", "next": "spread", "risk": "danger"},
                    {"label": "スクショした人を探して、文句を言う", "next": "spread", "risk": "danger"},
                ],
            },
            # 謝りに行く場面：本人の反応、先生と保護者の関わり（それでも消しきれない）
            "apology": {
                "stage": "場面5：友だちに謝る",
                "text": (
                    "昼休み。書かれた友だちのところへ、直接謝りに行きました。\n\n"
                    "友だちは、しばらく黙っていました…。"
                ),
                "choices": [
                    {"label": "話を最後まで聞く", "next": "end_trap_light", "risk": "safe"},
                ],
            },
            # 流出が広がる場面：友だちの反応はバラバラで、本人にも届く
            "spread": {
                "stage": "場面5：広がっていく",
                "text": (
                    "その日の夕方。様子を見ている間にも、スクショは広がっていました。\n\n"
                    "友だちの反応は、バラバラでした。"
                ),
                "choices": [
                    {"label": "届いたメッセージを読む", "next": "school", "risk": "safe"},
                ],
            },
            # 先生・保護者が関わってくる場面
            "school": {
                "stage": "場面6：先生と家の人",
                "text": (
                    "次の日、学校で先生に呼ばれました。\n\n"
                    "学校から、家の人にも連絡が行きました。"
                ),
                "choices": [
                    {"label": "先生の話を聞く", "next": "end_trap", "risk": "safe"},
                ],
            },
            "end_trap": {
                "ending": "trap",
                "text": (
                    "スクリーンショットは、次々に広がっていきました。"
                    "まとめアカウントにも載って、知らない人からのコメントも増えました。\n\n"
                    "書かれた友だちにも届いて、学校の先生からも話を聞かれることに"
                    "なりました。\n\n"
                    "投稿を消しても、スクショは誰かのスマホに残り続けます…。"
                ),
            },
            "end_trap_light": {
                "ending": "trap",
                "text": (
                    "すぐに投稿を消して、友だちに直接謝りました。"
                    "友だちは「もういいよ」と言ってくれました。\n\n"
                    "広がりは止まりましたが、スクショ自体は、まだ誰かのスマホに"
                    "残っているかもしれません。\n\n"
                    "書いてしまったことは、消しきれなかったのです…。"
                ),
            },
            "end_safe_reconcile": {
                "ending": "safe",
                "text": "直接話したら、誤解もとけて、仲直りできました。セーフ！",
            },
            "end_safe_consult": {
                "ending": "safe",
                "text": "みくに相談したら、気持ちが落ち着きました。悪口を書かずにすみました。セーフ！",
            },
        },
        "turning_points": [
            {
                "labels": ["フォロワーだけだし、愚痴を書いちゃう"],
                "title": "イライラを書いた場面",
                "what": (
                    "鍵付きでも、見ている人がスクリーンショットを撮れば、外に出せて"
                    "しまいます。「フォロワーだけ」という約束は、画面の中だけのものです。"
                ),
                "better": (
                    "書く前に「これが外に出たらどうなるか」を考える。"
                    "気持ちは、信頼できる人に直接話すか、相談する。"
                ),
                "alt": (
                    "書かずに、みくに相談していたら…気持ちは落ち着いて、"
                    "次の日に直接話して仲直りできていました。"
                ),
            },
            {
                "labels": ["まだ広がっていないかも。様子を見る", "スクショした人を探して、文句を言う"],
                "title": "流出が分かった後の場面",
                "what": (
                    "様子を見ている間にも、スクショを取った人を責めている間にも、"
                    "スクショは広がり続けます。"
                ),
                "better": (
                    "まず投稿を消して、書かれた友だちに直接謝る。"
                    "それでも、広がったスクショは消しきれません。"
                ),
                "alt": (
                    "すぐに消して謝っていたら…広がりは小さくて済みました。"
                    "でも、スクショ自体は誰かのスマホに残り続けます。"
                ),
            },
        ],
        "real_world": (
            "本当の世界では、鍵付きアカウントのスクショが広がって、友だちとの"
            "関係が壊れたり、学校全体に知られてしまったりすることがあります。\n\n"
            "消したつもりでも、誰かのスマホに残り続けます（デジタルタトゥー）。\n\n"
            "イライラした時に書いた言葉でも、広がってしまえば、書いた人の責任に"
            "なります。"
        ),
        "explanation": (
            "【なぜ危なかったか】\n"
            "鍵付きアカウントでも、見た人がスクリーンショットを撮れば、外に出せてしまいます。"
            "「鍵があるから安全」は思い込みです。一度広がったものは、消そうとしても消しきれません"
            "（デジタルタトゥー）。\n\n"
            "【大事な考え方】\n"
            "・鍵付きでも、人の悪口は書かない\n"
            "・むしゃくしゃしたら、直接話すか、先生や家の人に相談する\n"
            "・「見た人が外に出したら終わり」と考える"
        ),
        "summary_points": [
            "鍵付きでも、スクショを撮られれば外に出る",
            "人の悪口は書かない（書いた時点で、もう消しきれない）",
            "イライラしたら、直接話すか、信頼できる人に相談する",
        ],
    },
    "game": {
        "title": "シナリオ3　ゲームのチャット",
        "desc": "ゲームで仲良くなった人との、何気ないチャット。いつも通り答えていくと…？",
        "nodes": {
            "start": {
                "stage": "場面0：導入",
                "text": (
                    "オンラインゲームで、毎日のように一緒に遊ぶ人（名前はタロウ）ができました。\n\n"
                    "タロウはやさしくて、ゲームも上手です。\n\n"
                    "今日も、ゲームをしながらチャットしています。"
                ),
                "choices": [
                    {"label": "チャットを始める", "next": "talk1", "risk": "safe"},
                ],
            },
            # デコイ：ゲームの話題（無害）
            "talk1": {
                "stage": "場面1：ゲームの話題",
                "text": "タロウとチャットしています。",
                "ask": "昨日のボス戦、惜しかったね！今日は勝ちたいな",
                "time": "16:04",
                "choices": [
                    {"label": "だね！今日は絶対勝とう", "next": "talk2", "risk": "safe",
                     "reply": "だね！今日は絶対勝とう"},
                    {"label": "昨日はごめん、ミスった", "next": "talk2", "risk": "safe",
                     "reply": "昨日はごめん、ミスった"},
                ],
            },
            # デコイ：趣味の話題（無害）。自然な流れで次の質問につながる
            "talk2": {
                "stage": "場面2：休みの日の話",
                "text": "タロウとチャットしています。",
                "ask": "そういえば、休みの日って何してる？ぼくはサッカーやってるよ",
                "time": "16:07",
                "choices": [
                    {"label": "ぼくも外で遊ぶの好きだよ", "next": "q1", "risk": "safe",
                     "reply": "ぼくも外で遊ぶの好きだよ"},
                    {"label": "ゲームばっかりだよ（笑）", "next": "q1", "risk": "safe",
                     "reply": "ゲームばっかりだよ（笑）"},
                ],
            },
            # 分かれ目1：学校（会話の流れに紛れた質問）
            "q1": {
                "stage": "場面3：学校を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "ぼくはひまわり小学校だよ。ねえ、君はどこの学校に通ってるの？同じ学校だったら面白いのに",
                "time": "16:10",
                "topic": "学校の名前",
                "better": (
                    "学校の名前は、個人情報の中心です。ゲームの相手には言わない"
                    "約束にしておくと迷いません。「ひみつ」と流しても大丈夫です。"
                ),
                "alt": (
                    "「ひみつ」と流していたら…タロウは「そっか〜」と、"
                    "すぐにゲームの話題に戻っていました。"
                ),
                "choices": [
                    {"label": "あおぞら小学校だよ", "next": "talk3", "risk": "danger", "info": True,
                     "info_item": "学校の名前（あおぞら小学校）",
                     "reply": "あおぞら小学校だよ"},
                    {"label": "ひみつ〜。バレたら恥ずかしいし", "next": "talk3", "risk": "safe",
                     "reply": "ひみつ〜。バレたら恥ずかしいし"},
                    {"label": "それより、今日の作戦考えよう", "next": "talk3", "risk": "safe",
                     "reply": "それより、今日の作戦考えよう"},
                ],
            },
            # デコイ：好きな武器の話題（無害）
            "talk3": {
                "stage": "場面4：好きな武器の話",
                "text": "タロウとチャットしています。",
                "ask": "ところで、好きな武器ってある？ぼくは大剣派なんだ",
                "time": "16:15",
                "choices": [
                    {"label": "ぼくは弓！遠くから当てるの楽しい", "next": "q2", "risk": "safe",
                     "reply": "ぼくは弓！遠くから当てるの楽しい"},
                    {"label": "まだ決まってないや", "next": "q2", "risk": "safe",
                     "reply": "まだ決まってないや"},
                ],
            },
            # 分かれ目2：町
            "q2": {
                "stage": "場面5：町を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "弓か〜。ぼくはさくら町に住んでるよ。君の住んでる町ってどのへん？近かったら、イベントで会えるかも",
                "time": "16:19",
                "topic": "住んでいる町",
                "better": (
                    "「町くらいなら」と思っても、学校の情報と合わさると、"
                    "通学路のあたりまで絞り込めてしまいます。"
                ),
                "alt": (
                    "ぼかして答えていたら…タロウの手元には、組み合わせる"
                    "材料が1つも増えませんでした。"
                ),
                "choices": [
                    {"label": "みどり町だよ", "next": "talk4", "risk": "danger", "info": True,
                     "info_item": "住んでいる町（みどり町）",
                     "reply": "みどり町だよ"},
                    {"label": "わりと遠いと思うよ〜", "next": "talk4", "risk": "safe",
                     "reply": "わりと遠いと思うよ〜"},
                    {"label": "イベントはオンラインで十分（笑）", "next": "talk4", "risk": "safe",
                     "reply": "イベントはオンラインで十分（笑）"},
                ],
            },
            # デコイ：週末の予定（無害）
            "talk4": {
                "stage": "場面6：週末の予定",
                "text": "タロウとチャットしています。",
                "ask": "今度の休みに、ゲームの大会があるらしいよ。出る？",
                "time": "16:24",
                "choices": [
                    {"label": "出たい！練習しなきゃ", "next": "q3", "risk": "safe",
                     "reply": "出たい！練習しなきゃ"},
                    {"label": "見るだけにするかも", "next": "q3", "risk": "safe",
                     "reply": "見るだけにするかも"},
                ],
            },
            # 分かれ目3：最寄り駅
            "q3": {
                "stage": "場面7：最寄り駅を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "大会の日は、会場で待ち合わせできたらいいな。通学って電車？最寄り駅ってどこらへん？",
                "time": "16:28",
                "topic": "最寄り駅",
                "better": (
                    "最寄り駅が分かると、待ち伏せできる場所が分かってしまいます。"
                    "通学の方法も、詳しくは言わないのが安全です。"
                ),
                "alt": (
                    "答えなかったら…「どこで待てば会えるか」は、タロウには"
                    "分からないままでした。"
                ),
                "choices": [
                    {"label": "みどり駅だよ", "next": "q4", "risk": "danger", "info": True,
                     "info_item": "最寄り駅（みどり駅）",
                     "reply": "みどり駅だよ"},
                    {"label": "電車じゃないよ、歩きだよ", "next": "q4", "risk": "safe",
                     "reply": "電車じゃないよ、歩きだよ"},
                    {"label": "ひみつ〜", "next": "q4", "risk": "safe",
                     "reply": "ひみつ〜"},
                ],
            },
            # 分かれ目4：部活と帰り道
            "q4": {
                "stage": "場面8：部活と帰り道を聞かれた",
                "text": "タロウとチャットしています。",
                "ask": "チームの連絡用に知りたいんだけど、放課後って何してる？部活ある日は帰り遅くなる？",
                "time": "16:33",
                "topic": "部活と帰り道",
                "better": (
                    "部活と帰り道が分かると、「いつ・どこを通るか」まで分かって"
                    "しまいます。帰り道の話は、特に答えないようにしましょう。"
                ),
                "alt": (
                    "帰り道を答えなかったら…タロウがあなたを見つける方法は、"
                    "なくなっていました。"
                ),
                "choices": [
                    {"label": "サッカー部だよ。帰りは川沿いの道を通ってる", "next": "check", "risk": "danger", "info": True,
                     "info_item": "部活と帰り道（サッカー部・川沿いの道）",
                     "reply": "サッカー部だよ。帰りは川沿いの道を通ってる"},
                    {"label": "部活は内緒。帰ったらすぐゲーム（笑）", "next": "check", "risk": "safe",
                     "reply": "部活は内緒。帰ったらすぐゲーム（笑）"},
                    {"label": "日によるかな〜", "next": "check", "risk": "safe",
                     "reply": "日によるかな〜"},
                ],
            },
            # 結末は、答えてしまった個人情報の数で決まる（2つ以上で特定される）
            "check": {"dynamic_ending": True},
        },
        "real_world": (
            "本当の世界では、ゲームで知り合った人が、集めた情報をもとに、"
            "学校や家の近くまで来てしまう事件が起きています。\n\n"
            "相手が、本当に同じくらいの年の子どもとは限りません。\n\n"
            "少しずつ聞かれると「これくらいなら」と思って気づきにくいからこそ、"
            "「個人情報は、少しずつでも答えない」が大事です。"
        ),
        "explanation": (
            "【なぜ危なかったか】\n"
            "学校・町・最寄り駅・部活…。1つ1つは小さな情報でも、集めて組み合わせると、"
            "住んでいる場所や学校が分かってしまいます（モザイクのように組み合わさる、と言います）。"
            "質問がゲームの話題の合間に来るので、気づきにくいのが特徴です。\n\n"
            "【大事な考え方】\n"
            "・大事な情報は、少しずつでも答えない\n"
            "・しつこく聞かれたら、チャットをやめて、家の人や先生に相談する\n"
            "・相手がいい人そうに見えても、油断しない"
        ),
        "summary_points": [
            "小さな情報も、集まると組み合わさって特定される",
            "学校・町・最寄り駅・帰り道は、ゲームの相手に答えない",
            "しつこく聞かれたら、チャットをやめて家の人や先生に相談する",
        ],
    },
}


# ============================================================
# 画面まわり
# ============================================================
st.set_page_config(page_title="被害疑似体験シミュレーター", layout="centered")

st.markdown(
    """
    <style>
    .stButton > button {
        font-size: 1.35rem;
        padding: 0.9rem 1.2rem;
        border-radius: 12px;
        white-space: normal;
        height: auto;
    }
    .story {
        font-size: 1.45rem;
        line-height: 1.9;
        background-color: rgba(127, 127, 127, 0.08);
        padding: 1.2rem 1.4rem;
        border-radius: 12px;
        white-space: pre-wrap;
    }
    .ending-trap {
        font-size: 1.5rem;
        line-height: 1.9;
        background-color: rgba(217, 38, 50, 0.10);
        padding: 1.2rem 1.4rem;
        border-radius: 12px;
        white-space: pre-wrap;
    }
    .ending-safe {
        font-size: 1.5rem;
        line-height: 1.9;
        background-color: rgba(18, 138, 92, 0.10);
        padding: 1.2rem 1.4rem;
        border-radius: 12px;
        white-space: pre-wrap;
    }
    .post-card {
        border: 1px solid rgba(127, 127, 127, 0.4);
        border-radius: 14px;
        padding: 1rem 1.2rem;
        margin: 0.6rem 0;
        background-color: rgba(127, 127, 127, 0.05);
        font-size: 1.2rem;
        line-height: 1.8;
        white-space: pre-wrap;
    }
    .post-head {
        font-weight: 700;
        font-size: 1.25rem;
    }
    .post-meta {
        opacity: 0.65;
        font-size: 1.05rem;
    }
    .post-foot {
        opacity: 0.85;
        font-size: 1.1rem;
        margin-top: 0.4rem;
    }
    .notify {
        background-color: rgba(245, 166, 35, 0.16);
        border-left: 6px solid #f5a623;
        padding: 0.7rem 1rem;
        border-radius: 8px;
        font-size: 1.2rem;
        margin: 0.6rem 0;
    }
    /* ---- v6: 「その後」場面の時間見出し ---- */
    .after-head {
        display: inline-block;
        background-color: rgba(80, 80, 200, 0.14);
        border: 1px solid rgba(80, 80, 200, 0.45);
        color: inherit;
        padding: 0.25rem 0.9rem;
        border-radius: 999px;
        font-size: 1.15rem;
        font-weight: 700;
        margin: 0.8rem 0 0.4rem 0;
    }
    .phone-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        color: white;
        padding: 0.55rem 1rem;
        border-radius: 10px;
        font-size: 1.15rem;
        font-weight: 700;
        margin-bottom: 0.8rem;
    }
    /* ---- v4: 解説のタイムライン ---- */
    .tl { margin: 0.4rem 0 0.4rem 0.4rem; }
    .tl-item { display: flex; gap: 0.7rem; margin: 0.55rem 0; align-items: stretch; }
    .tl-dot {
        flex: 0 0 auto; width: 2.1rem; height: 2.1rem; border-radius: 50%;
        background-color: rgba(127, 127, 127, 0.25); color: inherit;
        display: flex; align-items: center; justify-content: center;
        font-size: 1.05rem; font-weight: 700; margin-top: 0.15rem;
    }
    .tl-item.star .tl-dot { background-color: #d97706; color: white; }
    .tl-item.end .tl-dot { background-color: #2563eb; color: white; }
    .tl-card {
        flex: 1; border: 1px solid rgba(127, 127, 127, 0.35); border-radius: 12px;
        padding: 0.55rem 0.9rem; background-color: rgba(127, 127, 127, 0.05);
    }
    .tl-item.star .tl-card {
        border: 2px solid #d97706; background-color: rgba(217, 119, 6, 0.10);
    }
    .tl-stage { font-size: 0.98rem; opacity: 0.7; }
    .tl-choice { font-size: 1.22rem; font-weight: 600; line-height: 1.5; }
    .tl-badge { color: #d97706; font-weight: 700; font-size: 1.05rem; margin-top: 0.15rem; }
    /* ---- v4: 危険度ゲージ ---- */
    .gauge-track {
        height: 1.5rem; border-radius: 999px; overflow: hidden;
        background-color: rgba(127, 127, 127, 0.22); margin: 0.3rem 0;
    }
    .gauge-fill { height: 100%; border-radius: 999px; }
    /* ---- v4: 情報の組み合わせ図 ---- */
    .combo { display: flex; flex-wrap: wrap; align-items: center; gap: 0.45rem; margin: 0.5rem 0; }
    .chip {
        border-radius: 999px; padding: 0.45rem 0.95rem; font-size: 1.12rem; font-weight: 700;
        border: 2px solid rgba(127, 127, 127, 0.4); background-color: rgba(127, 127, 127, 0.08);
    }
    .chip.got { border-color: #dc2626; background-color: rgba(220, 38, 38, 0.13); }
    .chip.safe { opacity: 0.55; }
    .combo-plus { font-size: 1.25rem; font-weight: 700; opacity: 0.7; }
    .combo-result {
        border: 2px solid #dc2626; border-radius: 12px; padding: 0.8rem 1.1rem;
        background-color: rgba(220, 38, 38, 0.08); font-size: 1.25rem; font-weight: 700;
        line-height: 1.6; margin-top: 0.4rem;
    }
    .combo-result.ok { border-color: #128a5c; background-color: rgba(18, 138, 92, 0.08); }
    /* ---- v4: 分かれ目カード／まとめカード ---- */
    .tp-card {
        border: 2px solid #d97706; border-radius: 14px; padding: 0.9rem 1.1rem;
        background-color: rgba(217, 119, 6, 0.07); margin: 0.6rem 0;
        font-size: 1.15rem; line-height: 1.75;
    }
    .tp-title { font-size: 1.3rem; font-weight: 700; margin-bottom: 0.3rem; }
    .summary-card {
        border: 2px solid #2563eb; border-radius: 14px; padding: 1rem 1.2rem;
        background-color: rgba(37, 99, 235, 0.07); margin: 0.6rem 0;
    }
    .summary-card .sc-title { font-size: 1.35rem; font-weight: 700; margin-bottom: 0.4rem; }
    .summary-card .sc-item { font-size: 1.22rem; line-height: 1.7; margin: 0.25rem 0; }
    /* ---- v13: 解説（物語スタイル）の場面見出しと注釈吹き出し ---- */
    .exp-scene-head {
        border-radius: 12px; padding: 0.6rem 1rem; margin: 1.1rem 0 0.5rem 0;
        background-color: rgba(217, 119, 6, 0.14); border: 2px solid #d97706;
        font-size: 1.28rem; font-weight: 700; line-height: 1.55;
    }
    .exp-scene-head .exp-star {
        display: inline-block; background-color: #d97706; color: #fff;
        border-radius: 999px; padding: 0.05rem 0.7rem; margin-right: 0.5rem;
        font-size: 1.05rem; font-weight: 700;
    }
    .exp-scene-head .exp-chosen {
        display: block; font-size: 1.08rem; font-weight: 600; opacity: 0.85;
        margin-top: 0.15rem;
    }
    .exp-note {
        position: relative; border-radius: 14px; padding: 0.7rem 1.05rem;
        margin: 0.45rem 0 0.45rem 1.1rem; font-size: 1.16rem; line-height: 1.7;
        border: 2px solid rgba(127, 127, 127, 0.45);
        background-color: rgba(127, 127, 127, 0.07);
    }
    .exp-note::before {
        content: ""; position: absolute; top: -11px; left: 1.6rem;
        border-left: 9px solid transparent; border-right: 9px solid transparent;
        border-bottom: 11px solid rgba(127, 127, 127, 0.45);
    }
    .exp-note .exp-note-label { font-weight: 700; font-size: 1.08rem; margin-bottom: 0.15rem; }
    .exp-note.danger { border-color: #dc2626; background-color: rgba(220, 38, 38, 0.07); }
    .exp-note.danger::before { border-bottom-color: #dc2626; }
    .exp-note.danger .exp-note-label { color: #dc2626; }
    .exp-note.better { border-color: #128a5c; background-color: rgba(18, 138, 92, 0.07); }
    .exp-note.better::before { border-bottom-color: #128a5c; }
    .exp-note.better .exp-note-label { color: #128a5c; }
    .exp-note.ig.danger { border-color: #e1306c; background-color: rgba(225, 48, 108, 0.06); }
    .exp-note.ig.danger::before { border-bottom-color: #e1306c; }
    .exp-note.ig.danger .exp-note-label { color: #e1306c; }
    .exp-note.x.danger { border-color: #1d9bf0; background-color: rgba(29, 155, 240, 0.07); }
    .exp-note.x.danger::before { border-bottom-color: #1d9bf0; }
    .exp-note.x.danger .exp-note-label { color: #1d9bf0; }
    .exp-note.fn {
        background-color: rgba(13, 10, 34, 0.94); color: #eaf6ff;
        border-color: #37c8f5; border-radius: 6px;
    }
    .exp-note.fn::before { border-bottom-color: #37c8f5; }
    .exp-note.fn.danger { border-color: #ffe93c; background-color: rgba(13, 10, 34, 0.94); }
    .exp-note.fn.danger::before { border-bottom-color: #ffe93c; }
    .exp-note.fn.danger .exp-note-label { color: #ffe93c; }
    .exp-note.fn.better { border-color: #4ade80; background-color: rgba(13, 10, 34, 0.94); }
    .exp-note.fn.better::before { border-bottom-color: #4ade80; }
    .exp-note.fn.better .exp-note-label { color: #4ade80; }
    /* ---- v4: ゲーム画面風チャット ---- */
    .game-frame {
        background-color: #0d1526; border: 3px solid #26355a; border-radius: 14px;
        overflow: hidden; margin: 0.5rem 0;
    }
    .game-status {
        display: flex; justify-content: space-between; align-items: center; gap: 0.6rem;
        background-color: #131f3d; color: #dbe7ff; padding: 0.5rem 0.9rem;
        font-size: 1.02rem; font-weight: 700; border-bottom: 2px solid #26355a;
    }
    .game-hp { display: inline-block; width: 5.2rem; height: 0.62rem; border-radius: 999px;
        background-color: #2a3a5f; overflow: hidden; vertical-align: middle; margin: 0 0.25rem; }
    .game-hp > span { display: block; height: 100%; width: 82%; background-color: #4ade80; }
    .game-log { padding: 0.7rem 0.9rem 0.9rem; font-size: 1.13rem; line-height: 1.65; }
    .gl-line { margin: 0.18rem 0; color: #c9d6f2; overflow-wrap: break-word; }
    .gl-time { color: #7d90b8; font-size: 0.95rem; }
    .gl-name-other { color: #ffd166; font-weight: 700; }
    .gl-name-me { color: #7dd3fc; font-weight: 700; }
    .gl-sys { color: #f5a623; text-align: center; font-size: 1.02rem; margin: 0.45rem 0; }
    .gl-typing { color: #8fa5cc; font-style: italic; }
    .gl-stamp { font-size: 2.3rem; line-height: 1.25; margin: 0.1rem 0 0.3rem 0.4rem; }
    .gl-new { background-color: rgba(255, 209, 102, 0.10); border-radius: 8px; padding: 0.15rem 0.4rem; }
    /* ---- v10: シナリオ3（ゲーム）フォートナイト風ゲーム画面 ---- */
    /* 商標ロゴ等は使わず、濃紺〜紫グラデーション＋水色/黄色アクセント＋
       角ばったパネルと太字斜め見出しで「雰囲気」だけを再現するオリジナルデザイン */
    .fn-frame {
        background: linear-gradient(155deg, #2b2f7a 0%, #4a1e7d 52%, #191233 100%);
        border: 3px solid #0d0921; border-radius: 10px; overflow: hidden;
        margin: 0.5rem 0; box-shadow: 0 10px 26px rgba(13, 9, 33, 0.35);
        color: #ffffff;
        font-family: "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .fn-topbar {
        display: flex; justify-content: space-between; align-items: center; gap: 0.6rem;
        background-color: rgba(8, 6, 24, 0.72); padding: 0.55rem 0.9rem;
        border-bottom: 3px solid #0d0921; flex-wrap: wrap;
    }
    .fn-player { display: flex; align-items: center; gap: 0.55rem; font-weight: 900;
        font-size: 1.12rem; font-style: italic; letter-spacing: 0.02em;
        white-space: nowrap; flex-shrink: 0; }
    .fn-ava { display: inline-flex; align-items: center; justify-content: center;
        width: 2.3rem; height: 2.3rem; font-size: 1.25rem; font-style: normal;
        background: linear-gradient(160deg, #57d7ff, #2f7fe0);
        clip-path: polygon(0 0, 100% 0, 100% 72%, 72% 100%, 0 100%); }
    .fn-lv { background-color: #ffe93c; color: #23233a; font-size: 0.82rem; font-weight: 900;
        padding: 0.08rem 0.45rem; font-style: normal; white-space: nowrap;
        clip-path: polygon(8% 0, 100% 0, 92% 100%, 0 100%); }
    .fn-chips { display: flex; gap: 0.45rem; align-items: center; flex-wrap: wrap; }
    .fn-chip { background-color: rgba(255, 255, 255, 0.13);
        border: 1.5px solid rgba(255, 255, 255, 0.35); white-space: nowrap;
        padding: 0.14rem 0.6rem; font-size: 0.98rem; font-weight: 700;
        clip-path: polygon(8% 0, 100% 0, 92% 100%, 0 100%); }
    .fn-party { display: flex; gap: 0.55rem; padding: 0.65rem 0.9rem 0.1rem; flex-wrap: wrap; }
    .fn-member { flex: 1 1 9.5rem; background-color: rgba(10, 8, 30, 0.55);
        border: 2px solid rgba(87, 215, 255, 0.35); padding: 0.45rem 0.6rem;
        clip-path: polygon(0 0, 100% 0, 100% 76%, 88% 100%, 0 100%); }
    .fn-member.me { border-color: #ffe93c; }
    .fn-member .fn-mname { font-weight: 900; font-style: italic; font-size: 1.02rem;
        white-space: nowrap; }
    .fn-member .fn-mstat { font-size: 0.82rem; color: #9be7ff; font-weight: 700; }
    .fn-playrow { padding: 0.55rem 0.9rem 0.2rem; }
    .fn-playbtn { display: block; text-align: center;
        background: linear-gradient(180deg, #ffe93c, #ffc61a);
        color: #23233a; font-weight: 900; font-style: italic; font-size: 1.35rem;
        letter-spacing: 0.14em; padding: 0.5rem 0;
        clip-path: polygon(2.5% 0, 100% 0, 97.5% 100%, 0 100%); }
    .fn-modebar { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap;
        padding: 0.6rem 0.9rem 0; }
    .fn-mode { background-color: #19b5e6; color: #0b1030; font-weight: 900; font-style: italic;
        font-size: 1.0rem; padding: 0.16rem 0.7rem;
        clip-path: polygon(6% 0, 100% 0, 94% 100%, 0 100%); }
    .fn-mode.lobby { background-color: #7bf0a2; }
    .fn-chat { margin: 0.65rem 0.9rem 0.9rem; background-color: rgba(8, 6, 24, 0.58);
        border: 2px solid rgba(87, 215, 255, 0.30); padding: 0.7rem 0.8rem 0.8rem; }
    .fn-chat-title { font-weight: 900; font-style: italic; letter-spacing: 0.06em;
        color: #9be7ff; font-size: 0.98rem; margin-bottom: 0.45rem; }
    .fn-msg { display: flex; margin: 0.34rem 0; }
    .fn-msg .fn-bub { max-width: 82%; padding: 0.42rem 0.7rem; font-size: 1.08rem;
        line-height: 1.55; overflow-wrap: break-word; }
    .fn-msg.other .fn-bub { background-color: rgba(255, 255, 255, 0.12);
        border-left: 4px solid #ffd166; color: #f4f7ff; border-radius: 2px 10px 10px 10px; }
    .fn-msg.me { justify-content: flex-end; }
    .fn-msg.me .fn-bub { background: linear-gradient(135deg, #19b5e6, #2f7fe0);
        color: #ffffff; border-radius: 10px 2px 10px 10px; }
    .fn-mhead { font-size: 0.8rem; font-weight: 800; margin-bottom: 0.12rem; }
    .fn-mhead .fn-mtime { color: rgba(255, 255, 255, 0.55); font-weight: 600; margin-left: 0.4rem; }
    .fn-name-taro { color: #ffd166; }
    .fn-name-yuki { color: #7bf0a2; }
    .fn-name-me { color: #bfefff; }
    .fn-msg.new .fn-bub { box-shadow: 0 0 0 2.5px #ffe93c; }
    .fn-sys { text-align: center; color: #ffe93c; font-size: 0.95rem; font-weight: 800;
        margin: 0.5rem 0; letter-spacing: 0.03em; }
    .fn-typing { color: rgba(255, 255, 255, 0.55); font-style: italic;
        font-size: 0.98rem; margin: 0.3rem 0; }
    .fn-stamp { font-size: 2.2rem; line-height: 1.25; margin: 0.1rem 0 0.3rem 0.4rem; }
    .fn-input { display: flex; justify-content: space-between; align-items: center;
        margin: 0 0.9rem 0.9rem; background-color: rgba(8, 6, 24, 0.75);
        border: 2px solid rgba(255, 255, 255, 0.28); padding: 0.5rem 0.8rem;
        color: rgba(255, 255, 255, 0.55); font-size: 1.0rem; }
    .fn-send { color: #23233a; background-color: #ffe93c; font-weight: 900; font-style: italic;
        padding: 0.1rem 0.7rem; clip-path: polygon(10% 0, 100% 0, 90% 100%, 0 100%); }
    .fn-choicebar { display: flex; justify-content: space-between; align-items: center;
        background-color: rgba(13, 10, 34, 0.94); border: 2px solid rgba(87, 215, 255, 0.4);
        border-radius: 8px; padding: 0.55rem 0.9rem; margin: 0.4rem 0 0.2rem;
        color: rgba(255, 255, 255, 0.55); font-size: 1.02rem; }
    .fn-transition { margin: 0.7rem 0; padding: 0.9rem 1.1rem; text-align: center;
        background-color: rgba(30, 30, 36, 0.92); color: #f5f5f5; border-radius: 10px;
        font-size: 1.18rem; font-weight: 800; line-height: 1.7; }
    .fn-transition .fn-tr-sub { display: block; font-size: 1.02rem; font-weight: 600; color: #cfcfcf; }
    /* ---- v7: シナリオ1（写真）Instagram風スマホ画面 ---- */
    .ig-phone {
        max-width: 400px; margin: 0.6rem auto; background-color: #ffffff; color: #111111;
        border: 3px solid #1f2430; border-radius: 34px; overflow: hidden;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .ig-status {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.5rem 1.15rem 0.15rem; font-size: 0.92rem; font-weight: 700;
    }
    .ig-status-icons { display: inline-flex; gap: 0.45rem; align-items: center; font-size: 0.85rem; }
    .ig-topbar {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.3rem 0.95rem 0.45rem; border-bottom: 1px solid #e6e6e6;
    }
    .ig-logo { font-family: "Segoe Script", "Brush Script MT", cursive; font-size: 1.45rem; font-weight: 700; }
    .ig-top-icons { display: inline-flex; gap: 0.95rem; align-items: center; flex: 0 0 auto; }
    .ig-icon { width: 25px; height: 25px; display: inline-block; vertical-align: middle; }
    .ig-profile { display: flex; align-items: center; gap: 0.65rem; padding: 0.55rem 0.9rem; }
    .ig-avatar {
        flex: 0 0 auto; width: 42px; height: 42px; border-radius: 50%;
        background: linear-gradient(45deg, #feda75, #fa7e1e, #d62976, #962fbf, #4f5bd5);
        display: flex; align-items: center; justify-content: center;
    }
    .ig-avatar > span {
        width: 36px; height: 36px; border-radius: 50%; background-color: #ffffff;
        display: flex; align-items: center; justify-content: center; font-size: 1.25rem;
    }
    .ig-avatar.sm { width: 36px; height: 36px; }
    .ig-avatar.sm > span { width: 30px; height: 30px; font-size: 1.05rem; }
    .ig-avatar.plain { background: #d9d9d9; }
    .ig-username { font-weight: 700; font-size: 1.02rem; line-height: 1.25; }
    .ig-sub { font-size: 0.85rem; color: #555555; line-height: 1.3; }
    .ig-dots { margin-left: auto; font-weight: 700; letter-spacing: 0.08rem; color: #333333; }
    .ig-photo svg { display: block; width: 100%; height: auto; }
    .ig-photo img { display: block; width: 100%; height: auto; }
    .ig-icon.sm { width: 21px; height: 21px; }
    .ig-input-icons { display: inline-flex; gap: 0.7rem; align-items: center; }
    .ig-actions { display: flex; align-items: center; gap: 1.0rem; padding: 0.55rem 0.9rem 0.1rem; }
    .ig-spacer { margin-left: auto; }
    .ig-likes { padding: 0.25rem 0.9rem 0; font-weight: 700; font-size: 0.98rem; }
    .ig-draft {
        margin: 0.4rem 0.9rem 0; display: inline-block; background-color: #fff4d6; color: #7a5200;
        border: 1px solid #e8c766; border-radius: 999px; padding: 0.12rem 0.7rem;
        font-size: 0.88rem; font-weight: 700;
    }
    .ig-caption { padding: 0.3rem 0.9rem 0; font-size: 0.98rem; line-height: 1.55; }
    .ig-comments { padding: 0.35rem 0.55rem 0.15rem; }
    .ig-comment {
        display: flex; gap: 0.55rem; align-items: flex-start; padding: 0.32rem 0.4rem;
        border-radius: 10px; font-size: 0.95rem; line-height: 1.5;
    }
    .ig-comment.alert { background-color: rgba(255, 48, 64, 0.08); border: 1.5px solid rgba(255, 48, 64, 0.55); }
    .ig-comment .tm { color: #8a8a8a; font-size: 0.8rem; margin-left: 0.4rem; }
    .ig-ava {
        flex: 0 0 auto; width: 30px; height: 30px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.0rem;
    }
    .ig-ava.big { width: 50px; height: 50px; font-size: 1.55rem; }
    /* プロフィール写真アイコン（tabibito88用）：丸枠いっぱいに写真を表示 */
    .ig-ava { position: relative; overflow: hidden; }
    .ig-ava img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; }
    .ig-addcomment { display: flex; gap: 0.55rem; align-items: center; padding: 0.25rem 0.9rem 0.55rem; color: #8a8a8a; font-size: 0.92rem; }
    .ig-posttime { padding: 0.35rem 0.9rem 0.75rem; color: #8a8a8a; font-size: 0.72rem; letter-spacing: 0.02rem; }
    .ig-comment-head {
        padding: 0.55rem 0.9rem; border-bottom: 1px solid #e6e6e6;
        font-weight: 700; text-align: center; font-size: 1.0rem;
    }
    /* ---- v7: Instagram風DM画面 ---- */
    .ig-dm-head { display: flex; align-items: center; gap: 0.6rem; padding: 0.5rem 0.9rem; border-bottom: 1px solid #e6e6e6; }
    .ig-back { font-size: 1.5rem; line-height: 1; color: #333333; }
    .ig-dm-head-icons { margin-left: auto; display: inline-flex; gap: 0.9rem; font-size: 1.15rem; }
    .ig-dm-body { padding: 0.9rem 0.9rem 1.0rem; background-color: #ffffff; min-height: 110px; }
    .ig-msg-row { display: flex; gap: 0.5rem; align-items: flex-end; margin: 0.45rem 0; }
    .ig-msg {
        background-color: #efefef; color: #111111; border-radius: 18px;
        padding: 0.55rem 0.85rem; font-size: 1.0rem; line-height: 1.55; max-width: 78%;
    }
    .ig-msg.me { background: linear-gradient(45deg, #962fbf, #d62976); color: #ffffff; margin-left: auto; }
    .ig-dm-input {
        margin: 0 0.7rem 0.8rem; border: 1.5px solid #d9d9d9; border-radius: 999px;
        padding: 0.5rem 1.0rem; color: #8a8a8a; font-size: 0.95rem;
        display: flex; justify-content: space-between; align-items: center;
    }
    .ig-dm-list-head { display: flex; justify-content: space-between; align-items: center; padding: 0.45rem 0.95rem 0.15rem; }
    .ig-search {
        margin: 0.35rem 0.9rem 0.3rem; background-color: #efefef; border-radius: 10px;
        padding: 0.45rem 0.8rem; color: #8a8a8a; font-size: 0.92rem;
    }
    .ig-dm-row { display: flex; gap: 0.7rem; align-items: center; padding: 0.6rem 0.9rem 0.9rem; }
    .ig-dm-row .prev { font-size: 0.88rem; color: #8a8a8a; line-height: 1.35; }
    .ig-dm-row.unread .prev { color: #111111; font-weight: 700; }
    .ig-unread-dot { margin-left: auto; flex: 0 0 auto; width: 10px; height: 10px; border-radius: 50%; background-color: #0095f6; }
    /* ---- v8: Instagram風の追加部品（下部ナビ・時刻区切り・既読・「その後」用） ---- */
    .ig-bottomnav {
        display: flex; justify-content: space-around; align-items: center;
        padding: 0.5rem 0.6rem 0.65rem; border-top: 1px solid #e6e6e6;
    }
    .ig-bottomnav .ig-icon { width: 26px; height: 26px; }
    .ig-nav-ava {
        width: 27px; height: 27px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.0rem;
        border: 1.5px solid #111111;
    }
    .ig-time-divider { text-align: center; color: #8a8a8a; font-size: 0.8rem; margin: 0.15rem 0 0.6rem; }
    .ig-msg-time { color: #8a8a8a; font-size: 0.72rem; align-self: center; flex: 0 0 auto; }
    .ig-read { color: #8a8a8a; font-size: 0.72rem; text-align: right; margin: 0.15rem 0.2rem 0 0; }
    .ig-dm-sender { font-size: 0.78rem; color: #8a8a8a; margin: 0.35rem 0 0.15rem 2.4rem; }
    .ig-back-head {
        display: flex; align-items: center; gap: 0.8rem; padding: 0.55rem 0.9rem;
        border-bottom: 1px solid #e6e6e6; font-weight: 700; font-size: 1.02rem;
    }
    .ig-follow-row { display: flex; gap: 0.7rem; align-items: center; padding: 0.85rem 0.9rem 0.95rem; }
    .ig-follow-btns { margin-left: auto; display: inline-flex; gap: 0.5rem; flex: 0 0 auto; }
    .ig-btn-approve {
        background-color: #0095f6; color: #ffffff; font-weight: 700; border-radius: 9px;
        padding: 0.42rem 0.95rem; font-size: 0.92rem; white-space: nowrap; flex: 0 0 auto;
    }
    .ig-btn-delete {
        background-color: #efefef; color: #111111; font-weight: 700; border-radius: 9px;
        padding: 0.42rem 0.95rem; font-size: 0.92rem; white-space: nowrap; flex: 0 0 auto;
    }
    /* ---- v8: 写真シナリオの選択肢まわり（文脈に合わせた入力欄風バー） ---- */
    .ig-choicebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #ffffff; color: #111111;
        border: 1.5px solid #d9d9d9; border-radius: 999px; padding: 0.5rem 1.0rem;
        font-size: 0.95rem; display: flex; justify-content: space-between; align-items: center;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .ig-choicebar .ph { color: #8a8a8a; display: inline-flex; align-items: center; gap: 0.55rem; }
    .ig-sharebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #ffffff; color: #111111;
        border: 1.5px solid #e0e0e0; border-radius: 14px; padding: 0.55rem 1.0rem;
        font-size: 0.98rem; display: flex; justify-content: space-between; align-items: center;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .ig-sharebar .share { color: #0095f6; font-weight: 700; }
    /* ---- v9: シナリオ2（鍵垢）X風スマホ画面 ---- */
    .x-phone {
        position: relative; max-width: 400px; margin: 0.6rem auto; background-color: #ffffff; color: #0f1419;
        border: 3px solid #0f1419; border-radius: 30px; overflow: hidden;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .x-status {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.5rem 1.15rem 0.15rem; font-size: 0.92rem; font-weight: 700;
    }
    .x-status-icons { display: inline-flex; gap: 0.45rem; align-items: center; font-size: 0.85rem; }
    .x-topbar { display: flex; align-items: center; padding: 0.35rem 0.95rem 0.4rem; }
    .x-logo { flex: 1; text-align: center; font-size: 1.55rem; font-weight: 900; line-height: 1; }
    .x-top-ava {
        width: 32px; height: 32px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.05rem; flex: 0 0 auto;
    }
    .x-top-side { width: 32px; display: inline-flex; justify-content: flex-end; align-items: center; flex: 0 0 auto; }
    .x-icon { width: 21px; height: 21px; display: inline-block; vertical-align: middle; }
    .x-tabs { display: flex; border-bottom: 1px solid #eff3f4; }
    .x-tab {
        flex: 1; text-align: center; padding: 0.65rem 0 0.55rem; color: #536471;
        font-size: 0.95rem; font-weight: 500; border-bottom: 4px solid transparent;
    }
    .x-tab.active { color: #0f1419; font-weight: 800; border-bottom-color: #1d9bf0; }
    .x-detail-head { display: flex; align-items: center; gap: 0.9rem; padding: 0.5rem 0.95rem 0.55rem; }
    .x-detail-head > div { flex: 1; min-width: 0; }
    .x-detail-title { font-weight: 800; font-size: 1.08rem; line-height: 1.3; }
    .x-detail-title .x-lock { vertical-align: -2px; margin-left: 0.15rem; }
    .x-detail-sub { color: #536471; font-size: 0.82rem; line-height: 1.3; }
    .x-back { font-size: 1.35rem; line-height: 1; color: #0f1419; }
    .x-post { display: flex; gap: 0.6rem; padding: 0.7rem 0.9rem 0.55rem; border-bottom: 1px solid #eff3f4; }
    .x-post.alert { background-color: rgba(244, 33, 46, 0.05); }
    .x-ava {
        flex: 0 0 auto; width: 42px; height: 42px; border-radius: 50%; background-color: #e8e8e8;
        display: inline-flex; align-items: center; justify-content: center; font-size: 1.3rem;
    }
    .x-ava.sm { width: 34px; height: 34px; font-size: 1.05rem; }
    .x-ava.big { width: 62px; height: 62px; font-size: 1.9rem; border: 3.5px solid #ffffff; }
    .x-post-main { flex: 1; min-width: 0; }
    .x-name-row { display: flex; align-items: center; gap: 0.3rem; font-size: 0.95rem; flex-wrap: wrap; }
    .x-name { font-weight: 800; color: #0f1419; }
    .x-lock { width: 15px; height: 15px; flex: 0 0 auto; }
    .x-handle { color: #536471; font-size: 0.9rem; }
    .x-dots { margin-left: auto; color: #536471; font-weight: 700; letter-spacing: 0.05rem; }
    .x-body { font-size: 0.99rem; line-height: 1.55; white-space: pre-wrap; overflow-wrap: break-word; margin-top: 0.1rem; }
    .x-body.big { font-size: 1.12rem; line-height: 1.65; }
    .x-post-time { color: #536471; font-size: 0.85rem; margin-top: 0.45rem; padding-bottom: 0.45rem; border-bottom: 1px solid #eff3f4; }
    .x-actions { display: flex; justify-content: space-between; max-width: 350px; margin-top: 0.4rem; padding-bottom: 0.15rem; }
    .x-act { display: inline-flex; align-items: center; gap: 0.28rem; color: #536471; font-size: 0.84rem; white-space: nowrap; }
    .x-act .x-icon { width: 19px; height: 19px; }
    .x-act.on-rt { color: #00ba7c; font-weight: 700; }
    .x-act.on-like { color: #f91880; font-weight: 700; }
    .x-act-set { display: inline-flex; gap: 0.8rem; color: #536471; }
    .x-quote { border: 1.5px solid #cfd9de; border-radius: 14px; padding: 0.55rem 0.7rem 0.6rem; margin-top: 0.5rem; }
    .x-shot {
        border: 1.5px solid #cfd9de; border-radius: 14px; background-color: #f7f9f9;
        padding: 0.55rem 0.7rem 0.65rem; margin-top: 0.5rem;
    }
    .x-shot-label { font-size: 0.8rem; font-weight: 700; color: #536471; margin-bottom: 0.35rem; }
    .x-shot-cap { font-size: 0.85rem; color: #536471; line-height: 1.5; margin-top: 0.4rem; }
    .x-fab {
        position: absolute; right: 14px; bottom: 66px; width: 54px; height: 54px; border-radius: 50%;
        background-color: #1d9bf0; display: flex; align-items: center; justify-content: center;
        box-shadow: 0 4px 14px rgba(29, 155, 240, 0.5);
    }
    .x-fab .x-icon { width: 26px; height: 26px; }
    .x-bottomnav {
        display: flex; justify-content: space-around; align-items: center;
        padding: 0.55rem 0.6rem 0.65rem; border-top: 1px solid #eff3f4; background-color: #ffffff;
    }
    .x-bottomnav .x-icon { width: 25px; height: 25px; }
    .x-nav-item { position: relative; display: inline-flex; }
    .x-nav-badge {
        position: absolute; top: -5px; right: -8px; background-color: #1d9bf0; color: #ffffff;
        font-size: 0.62rem; font-weight: 800; border-radius: 999px; padding: 0.05rem 0.32rem; line-height: 1.3;
    }
    /* ---- v9: X風プロフィール（鍵付きアカウント） ---- */
    .x-cover { height: 72px; background: linear-gradient(120deg, #4c1d95, #7c3aed 55%, #1d9bf0); }
    .x-profile-body { padding: 0 0.95rem 0.6rem; }
    .x-profile-top { display: flex; justify-content: space-between; align-items: flex-end; margin-top: -24px; }
    .x-followbtn {
        background-color: #0f1419; color: #ffffff; font-weight: 800; font-size: 0.85rem;
        border-radius: 999px; padding: 0.38rem 0.95rem;
    }
    .x-profile-name { font-weight: 800; font-size: 1.18rem; margin-top: 0.35rem; display: flex; align-items: center; gap: 0.3rem; }
    .x-profile-handle { color: #536471; font-size: 0.92rem; }
    .x-locknote {
        display: flex; gap: 0.6rem; background-color: #f7f9f9; border-radius: 12px;
        padding: 0.6rem 0.75rem; margin-top: 0.6rem; font-size: 0.9rem; line-height: 1.5;
    }
    .x-locknote .ttl { font-weight: 800; }
    .x-counts { display: flex; gap: 1.1rem; margin-top: 0.6rem; font-size: 0.92rem; color: #536471; }
    .x-counts b { color: #0f1419; }
    .x-follower-list { padding: 0.55rem 0.95rem 0.75rem; font-size: 0.9rem; color: #536471; line-height: 1.6; border-top: 1px solid #eff3f4; }
    .x-follower-list .ttl { color: #0f1419; font-weight: 800; font-size: 0.92rem; }
    /* ---- v9: X風DM画面・メッセージ一覧 ---- */
    .x-dm-body { padding: 0.85rem 0.9rem 0.95rem; min-height: 110px; }
    .x-dm-body .x-shot { margin-top: 0.6rem; }
    .x-msg-row { display: flex; gap: 0.5rem; align-items: flex-end; margin: 0.45rem 0; }
    .x-msg {
        background-color: #eff3f4; color: #0f1419; border-radius: 20px 20px 20px 6px;
        padding: 0.55rem 0.85rem; font-size: 0.99rem; line-height: 1.55; max-width: 78%;
    }
    .x-msg.me { background-color: #1d9bf0; color: #ffffff; border-radius: 20px 20px 6px 20px; margin-left: auto; }
    .x-msg-time { color: #536471; font-size: 0.72rem; text-align: center; margin: 0.4rem 0 0.2rem; }
    .x-dm-input {
        margin: 0 0.7rem 0.8rem; background-color: #eff3f4; border-radius: 999px;
        padding: 0.52rem 1.0rem; color: #536471; font-size: 0.95rem;
        display: flex; justify-content: space-between; align-items: center;
    }
    .x-dm-list-row { display: flex; gap: 0.65rem; align-items: flex-start; padding: 0.65rem 0.9rem; border-bottom: 1px solid #eff3f4; }
    .x-dm-list-row > div { flex: 1; min-width: 0; }
    .x-dm-list-row .prev { font-size: 0.88rem; color: #536471; line-height: 1.45; }
    .x-dm-list-row.unread .prev { color: #0f1419; font-weight: 700; }
    .x-dm-list-row .tm { margin-left: auto; color: #536471; font-size: 0.8rem; flex: 0 0 auto; }
    .x-unread-dot { flex: 0 0 auto; width: 9px; height: 9px; border-radius: 50%; background-color: #1d9bf0; margin-top: 0.4rem; }
    /* ---- v9: 鍵垢シナリオの選択肢まわり（入力欄風バー） ---- */
    .x-composebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #ffffff; color: #0f1419;
        border: 1.5px solid #e3e8ea; border-radius: 16px; padding: 0.6rem 0.95rem;
        display: flex; align-items: center; gap: 0.6rem;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    .x-composebar .ph { color: #536471; font-size: 1.0rem; flex: 1; }
    .x-postbtn {
        background-color: #1d9bf0; color: #ffffff; font-weight: 800; font-size: 0.9rem;
        border-radius: 999px; padding: 0.4rem 1.0rem; opacity: 0.55; white-space: nowrap;
    }
    .x-choicebar {
        max-width: 400px; margin: 0.25rem auto 0.15rem; background-color: #eff3f4; color: #536471;
        border-radius: 999px; padding: 0.52rem 1.0rem; font-size: 0.95rem;
        display: flex; justify-content: space-between; align-items: center;
        font-family: -apple-system, "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
    }
    /* ---- v14: 滑らかなアニメーション（短く、操作をブロックしない） ---- */
    @keyframes simFadeIn { from { opacity: 0; } to { opacity: 1; } }
    @keyframes simRiseIn {
        from { opacity: 0; transform: translateY(10px); }
        to { opacity: 1; transform: none; }
    }
    @keyframes simPop {
        0% { transform: scale(1); }
        40% { transform: scale(1.3); }
        100% { transform: scale(1); }
    }
    @keyframes fnTypingBlink { 0%, 100% { opacity: 0.45; } 50% { opacity: 1; } }
    /* 場面の切り替わりは、枠全体がふわっと現れる */
    .ig-phone, .x-phone, .fn-frame { animation: simFadeIn 0.25s ease both; }
    /* コメント・ポスト・DMは下からふわっと現れる */
    .ig-comment, .ig-msg-row, .x-post, .x-msg-row, .x-dm-list-row {
        animation: simRiseIn 0.3s ease both;
    }
    /* ゲーム：新しい発言だけが現れる（ログ全体は毎回動かさない） */
    .fn-msg.new { animation: simRiseIn 0.3s ease both; }
    .fn-stamp { animation: simPop 0.3s ease both; }
    /* 「入力中…」は静かに明滅させ、メッセージ出現につなげる */
    .fn-typing { animation: fnTypingBlink 1.1s ease-in-out infinite; }
    /* いいね・リポスト済みアイコンの小さなポップ */
    .x-act.on-like .x-icon, .x-act.on-rt .x-icon { animation: simPop 0.35s ease both; }
    @media (prefers-reduced-motion: reduce) {
        .ig-phone, .x-phone, .fn-frame, .ig-comment, .ig-msg-row,
        .x-post, .x-msg-row, .x-dm-list-row, .fn-msg.new, .fn-stamp,
        .fn-typing, .x-act.on-like .x-icon, .x-act.on-rt .x-icon {
            animation: none !important;
        }
    }
    /* ---- v14: X風Web版レイアウト（広い幅のときだけ3カラムにする） ---- */
    /* 狭い幅ではラッパーは display:contents で、従来のスマホ版のまま */
    .x-web { display: contents; }
    .x-nav, .x-aside { display: none; }
    .x-nav-item {
        display: flex; align-items: center; gap: 1.0rem;
        padding: 0.6rem 0.8rem; border-radius: 999px; font-size: 1.12rem; color: #0f1419;
    }
    .x-nav-item.active { font-weight: 800; }
    .x-nav-logo { font-size: 1.8rem; font-weight: 900; padding: 0.3rem 0.8rem 0.7rem; }
    .x-nav-postbtn {
        margin-top: 0.7rem; background-color: #1d9bf0; color: #ffffff; text-align: center;
        font-weight: 800; font-size: 1.05rem; border-radius: 999px; padding: 0.75rem 0;
        box-shadow: 0 4px 14px rgba(29, 155, 240, 0.4);
    }
    .x-nav-profile { margin-top: auto; display: flex; align-items: center; gap: 0.6rem; padding: 0.6rem 0.8rem; }
    .x-nav-profile .who { line-height: 1.3; }
    .x-nav-profile .who .nm { font-weight: 800; font-size: 0.95rem; }
    .x-nav-profile .who .hd { color: #536471; font-size: 0.85rem; }
    .x-aside-search {
        background-color: #eff3f4; border-radius: 999px; padding: 0.6rem 1.1rem;
        color: #536471; font-size: 0.95rem; margin-bottom: 0.9rem;
        display: flex; align-items: center; gap: 0.5rem;
    }
    .x-aside-box { background-color: #f7f9f9; border-radius: 16px; padding: 0.8rem 1.0rem; margin-bottom: 0.9rem; }
    .x-aside-title { font-weight: 800; font-size: 1.12rem; margin-bottom: 0.55rem; }
    .x-aside-trend { padding: 0.4rem 0; }
    .x-aside-trend .cat { color: #536471; font-size: 0.8rem; }
    .x-aside-trend .kw { font-weight: 800; font-size: 0.97rem; }
    .x-aside-trend .cnt { color: #536471; font-size: 0.8rem; }
    .x-aside-user { display: flex; align-items: center; gap: 0.6rem; padding: 0.4rem 0; }
    .x-aside-user .who { line-height: 1.3; }
    .x-aside-user .who .nm { font-weight: 800; font-size: 0.93rem; }
    .x-aside-user .who .hd { color: #536471; font-size: 0.85rem; }
    .x-aside-followbtn {
        margin-left: auto; background-color: #0f1419; color: #ffffff; font-weight: 800;
        font-size: 0.83rem; border-radius: 999px; padding: 0.34rem 0.9rem; flex: 0 0 auto;
    }
    .x-aside-foot { color: #536471; font-size: 0.75rem; line-height: 1.7; padding: 0 0.4rem; }
    @media (min-width: 1000px) {
        .x-web { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
        .x-nav {
            display: flex; flex-direction: column; flex: 0 0 250px;
            padding: 0.7rem 0.9rem 1rem; position: sticky; top: 0; height: 100dvh;
        }
        .x-web .x-phone {
            flex: 0 1 600px; max-width: 600px; margin: 0;
            border: none; border-radius: 0; box-shadow: none;
            border-left: 1px solid #eff3f4; border-right: 1px solid #eff3f4;
        }
        /* Web版には無いスマホ用部品は隠す */
        .x-web .x-status, .x-web .x-bottomnav, .x-web .x-fab { display: none; }
    }
    @media (min-width: 1000px) and (max-width: 1279px) {
        /* 中間の幅ではナビをアイコンだけの細い列にする（実物と同じ段階変化） */
        .x-nav { flex-basis: 84px; align-items: center; padding: 0.7rem 0.4rem 1rem; }
        .x-nav-item { padding: 0.6rem; }
        .x-nav-item .x-nav-label, .x-nav-profile .who { display: none; }
        .x-nav-postbtn { font-size: 0; width: 50px; height: 50px; border-radius: 50%; padding: 0; }
        .x-nav-postbtn::after { content: "＋"; font-size: 1.4rem; line-height: 50px; }
    }
    @media (min-width: 1120px) {
        .x-aside { display: block; flex: 0 0 330px; padding: 0.7rem 1.1rem; position: sticky; top: 0; }
    }
    /* ---- v15: 解説など狭いコンテナ内でのX Web版レイアウト ----
       解説画面では表示コンテナが約700pxしかないのに、ビューポート基準の
       メディアクエリで3カラムが発動し、タイムライン列が押しつぶされて
       いた。そのため解説側では専用クラス x-web-compact を使い、
       ビューポート幅によらず「アイコンのみの細いナビ列＋タイムライン列」
       の2列に固定する（右サイドバーは出さない）。 */
    .x-web-compact { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
    .x-web-compact .x-nav {
        display: flex; flex-direction: column; flex: 0 0 84px; align-items: center;
        padding: 0.7rem 0.4rem 1rem; background-color: #ffffff;
        position: static; height: auto;
    }
    .x-web-compact .x-nav-item { padding: 0.6rem; }
    .x-web-compact .x-nav-item .x-nav-label, .x-web-compact .x-nav-profile .who { display: none; }
    .x-web-compact .x-nav-postbtn { font-size: 0; width: 50px; height: 50px; border-radius: 50%; padding: 0; }
    .x-web-compact .x-nav-postbtn::after { content: "＋"; font-size: 1.4rem; line-height: 50px; }
    .x-web-compact .x-aside { display: none; }
    .x-web-compact .x-phone {
        flex: 0 1 600px; max-width: 600px; margin: 0;
        border: none; border-radius: 0; box-shadow: none;
        border-left: 1px solid #eff3f4; border-right: 1px solid #eff3f4;
    }
    .x-web-compact .x-status, .x-web-compact .x-bottomnav, .x-web-compact .x-fab { display: none; }
    /* ---- v14: Instagram風Web版レイアウト（従来描画フォールバック／解説の再現用） ---- */
    .igw { display: contents; }
    .igw-nav, .igw-aside { display: none; }
    .igw-logo {
        font-family: "Segoe Script", "Brush Script MT", cursive;
        font-size: 1.5rem; font-weight: 700; padding: 0.4rem 0.7rem 1.1rem;
    }
    .igw-navitem {
        display: flex; align-items: center; gap: 0.9rem;
        padding: 0.62rem 0.7rem; border-radius: 9px; font-size: 1.0rem; color: #111111;
    }
    .igw-navitem.active { font-weight: 800; }
    .igw-profile { display: flex; align-items: center; gap: 0.7rem; padding: 0.2rem 0.2rem 1.0rem; }
    .igw-sug-head {
        display: flex; justify-content: space-between; align-items: center;
        color: #8a8a8a; font-weight: 700; font-size: 0.9rem; margin-bottom: 0.5rem;
    }
    .igw-sug-head span:last-child { color: #111111; font-size: 0.8rem; }
    .igw-sug { display: flex; align-items: center; gap: 0.65rem; padding: 0.32rem 0; }
    .igw-sug .who { line-height: 1.3; }
    .igw-sug .who b { font-size: 0.92rem; }
    .igw-sug .who div { font-size: 0.8rem; color: #8a8a8a; }
    .igw-sug .follow { margin-left: auto; color: #0095f6; font-size: 0.82rem; font-weight: 700; flex: 0 0 auto; }
    .igw-foot { margin-top: 1.4rem; font-size: 0.72rem; color: #c7c7c7; line-height: 1.7; }
    @media (min-width: 1024px) {
        .igw { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
        .igw-nav {
            display: flex; flex-direction: column; flex: 0 0 245px;
            border-right: 1px solid #dbdbdb; padding: 1.5rem 0.75rem 1rem;
            position: sticky; top: 0; height: 100dvh; background-color: #ffffff;
        }
        .igw .ig-phone {
            flex: 0 1 630px; max-width: 630px; margin: 0;
            border: none; border-radius: 0; box-shadow: none;
            border-left: 1px solid #dbdbdb; border-right: 1px solid #dbdbdb;
        }
        .igw .ig-status, .igw .ig-bottomnav { display: none; }
    }
    @media (min-width: 1280px) {
        .igw-aside { display: block; flex: 0 0 320px; padding: 2.0rem 1.1rem; position: sticky; top: 0; }
    }
    /* ---- v15: 解説など狭いコンテナ内でのInstagram Web版レイアウト ----
       解説画面では表示コンテナが約700pxしかないのに、ビューポート基準の
       メディアクエリで3列レイアウトが発動し、フィード列が押しつぶされて
       いた。そのため解説側では専用クラス igw-compact を使い、ビューポート
       幅によらず「アイコンのみの細いナビ列＋フィード列」の2列に固定する
       （右おすすめ列は出さない）。プレイ画面（全幅）の3列表示は従来どおり。 */
    .igw-compact { display: flex; justify-content: center; align-items: flex-start; background-color: #ffffff; }
    .igw-compact .igw-nav {
        display: flex; flex-direction: column; align-items: center;
        flex: 0 0 72px; padding: 1.2rem 0.3rem 1rem;
        border-right: 1px solid #dbdbdb; background-color: #ffffff;
        position: static; height: auto;
    }
    .igw-compact .igw-logo { display: none; }
    .igw-compact .igw-navitem { padding: 0.62rem; gap: 0; }
    .igw-compact .igw-navitem > span:last-child { display: none; }
    .igw-compact .igw-aside { display: none; }
    .igw-compact .ig-phone {
        flex: 0 1 630px; max-width: 630px; margin: 0;
        border: none; border-radius: 0; box-shadow: none;
        border-right: 1px solid #dbdbdb;
    }
    .igw-compact .ig-status, .igw-compact .ig-bottomnav { display: none; }
    /* ---- v14: ゲーム画面の狭い幅向けコンパクト配置 ---- */
    @media (max-width: 640px) {
        .fn-topbar { padding: 0.45rem 0.6rem; gap: 0.4rem; }
        .fn-player { font-size: 0.98rem; gap: 0.4rem; }
        .fn-ava { width: 1.9rem; height: 1.9rem; font-size: 1.05rem; }
        .fn-chip { font-size: 0.82rem; padding: 0.1rem 0.45rem; }
        .fn-party { padding: 0.5rem 0.6rem 0.05rem; gap: 0.4rem; }
        .fn-member { flex: 1 1 7.2rem; padding: 0.35rem 0.5rem; }
        .fn-member .fn-mname { font-size: 0.92rem; }
        .fn-playrow { padding: 0.45rem 0.6rem 0.15rem; }
        .fn-playbtn { font-size: 1.08rem; padding: 0.4rem 0; }
        .fn-modebar { padding: 0.5rem 0.6rem 0; gap: 0.4rem; }
        .fn-mode { font-size: 0.9rem; }
        .fn-chat { margin: 0.5rem 0.6rem 0.6rem; padding: 0.55rem 0.6rem 0.6rem; }
        .fn-msg .fn-bub { max-width: 92%; font-size: 0.99rem; padding: 0.36rem 0.6rem; }
        .fn-input { margin: 0 0.6rem 0.6rem; padding: 0.42rem 0.6rem; font-size: 0.92rem; }
        .fn-transition { font-size: 1.05rem; padding: 0.7rem 0.8rem; }
    }
    /* ---- v14: 解説の冒頭で後から明かす「実は…」の導入 ---- */
    .exp-intro {
        border: 2px solid #d9d9d9; border-radius: 14px; background-color: #fffdf5;
        padding: 0.9rem 1.05rem; margin: 0.4rem 0 0.6rem;
        font-size: 1.02rem; line-height: 1.65;
    }
    .exp-intro-head { font-weight: 800; font-size: 1.2rem; margin-bottom: 0.35rem; }
    .exp-intro-did { margin-top: 0.55rem; font-weight: 700; }
    .exp-intro-item { margin-left: 0.4rem; }
    .exp-intro-foot { margin-top: 0.55rem; color: #555555; }
    .exp-intro.ig { border-color: #e1306c; background-color: rgba(225, 48, 108, 0.05); }
    .exp-intro.x { border-color: #1d9bf0; background-color: rgba(29, 155, 240, 0.05); }
    .exp-intro.fn {
        background-color: rgba(13, 10, 34, 0.94); color: #eaf6ff;
        border-color: #37c8f5; border-radius: 6px;
    }
    .exp-intro.fn .exp-intro-foot { color: #9be7ff; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------- セッション状態の初期化 ----------
ss = st.session_state
ss.setdefault("screen", "id")        # id / select / play / ending / aftermath / explain
ss.setdefault("user_id", "")
ss.setdefault("scenario", None)
ss.setdefault("node", "start")
ss.setdefault("attempt", 1)
ss.setdefault("info_count", 0)
ss.setdefault("info_items", [])      # 渡してしまった個人情報の名前（シナリオ3の解説用）
ss.setdefault("history", [])         # [(場面, 選択肢), ...]
ss.setdefault("node_path", [])       # 遷移してきた場面IDのスタック（「一つ前に戻る」用・記録には影響しない）
ss.setdefault("outcome", None)       # "trap" / "safe" / "caution"
ss.setdefault("ending_text", "")
ss.setdefault("ending_node", None)   # 到達した結末場面のID（結末画面の演出用）
ss.setdefault("aftermath_step", 0)   # 「その後」場面の表示位置（v6・演出専用、記録には影響しない）


def start_scenario(scenario_id):
    """シナリオを開始する（試行回数は完了回数+1で決める）。"""
    ss.scenario = scenario_id
    ss.node = "start"
    ss.attempt = count_finished_attempts(ss.user_id, scenario_id) + 1
    ss.info_count = 0
    ss.info_items = []
    ss.history = []
    ss.node_path = []
    ss.outcome = None
    ss.ending_text = ""
    ss.ending_node = None
    ss.aftermath_step = 0
    ss.screen = "play"


def reset_run_state():
    """進行中のシナリオの状態をリセットする（画面移動用。ログは残る）。"""
    ss.scenario = None
    ss.node = "start"
    ss.attempt = 1
    ss.info_count = 0
    ss.info_items = []
    ss.history = []
    ss.node_path = []
    ss.outcome = None
    ss.ending_text = ""
    ss.ending_node = None
    ss.aftermath_step = 0


def finish_run(outcome, ending_text, outcome_label):
    """結末に到達したときの処理（結末行をログに記録する）。"""
    append_log(ss.user_id, ss.scenario, "結末", outcome_label,
               "はい" if outcome == "trap" else "いいえ", ss.attempt)
    ss.outcome = outcome
    ss.ending_text = ending_text
    ss.screen = "ending"


def choose(choice):
    """選択肢ボタンが押されたときの処理。"""
    sc = SCENARIOS[ss.scenario]
    node = sc["nodes"][ss.node]
    # 選択そのものをログに記録
    append_log(ss.user_id, ss.scenario, node["stage"], choice["label"],
               "はい" if choice.get("risk") == "danger" else "いいえ", ss.attempt)
    ss.history.append((node["stage"], choice["label"]))
    if choice.get("info"):
        ss.info_count += 1
        ss.info_items.append(choice.get("info_item", "個人情報"))

    ss.ending_node = choice["next"]
    nxt = sc["nodes"][choice["next"]]
    if nxt.get("dynamic_ending"):
        # シナリオ3：答えた個人情報の数で結末が決まる
        if ss.info_count >= 2:
            finish_run(
                "trap",
                "数日後の夕方。学校の帰り道、川沿いの道を歩いていると、"
                "知らない大人に声をかけられました。\n\n"
                "「タロウだよ。ゲームの。いつもこの道を通るんだね」\n\n"
                "タロウは、あなたが答えた学校・町・駅・帰り道を組み合わせて、"
                "待つ場所と時間を当ててしまったのです。\n\n"
                "怖くなって、近くのコンビニにかけこんで、家の人に電話しました…。",
                "罠にかかった（情報を組み合わせて特定された）",
            )
        elif ss.info_count == 1:
            finish_run(
                "caution",
                "1つだけ答えてしまいました。タロウは「もっと知りたいな」と"
                "言っていましたが、今回はそれ以上は分からなかったようです。\n\n"
                "でも、情報は集まると組み合わされてしまいます。"
                "あと1つ答えていたら、危なかったかもしれません…。",
                "回避できた（1つだけ答えた）",
            )
        else:
            finish_run(
                "safe",
                "大事な情報は1つも答えませんでした。タロウは、それ以上聞いてきませんでした。セーフ！",
                "回避できた",
            )
    elif "ending" in nxt:
        outcome_label = {
            "trap": "罠にかかった",
            "caution": "間一髪で回避できた",
            "safe": "回避できた",
        }[nxt["ending"]]
        finish_run(nxt["ending"], nxt["text"], outcome_label)
    else:
        # 「一つ前に戻る」用に、遷移元の場面を積んでおく（ログには影響しない）
        ss.node_path.append(ss.node)
        ss.node = choice["next"]
    st.rerun()

def go_back_one_scene():
    """一つ前の場面に戻る（プレイ中のみ・最初の場面では戻れない）。

    ログは一切書かない・消さない・上書きしない。直前の選択を
    ss.history から取り除いて場面を巻き戻すだけなので、選び直した
    選択は通常の choose() であらためてログに追記され、最初の選択の
    行も選び直しの行も、両方ログに残る。
    ゲームシナリオで個人情報を答えていた場合は、その分も巻き戻す。
    """
    if ss.screen != "play" or not ss.node_path:
        return
    prev_node = ss.node_path.pop()
    if ss.history:
        stage, label = ss.history.pop()
        _n, c = find_choice(ss.scenario, stage, label)
        if c is not None and c.get("info"):
            ss.info_count = max(0, ss.info_count - 1)
            item = c.get("info_item", "個人情報")
            for i in range(len(ss.info_items) - 1, -1, -1):
                if ss.info_items[i] == item:
                    del ss.info_items[i]
                    break
    ss.node = prev_node
    ss.ending_node = None
    st.rerun()


def find_choice(scenario_id, stage, label):
    """(場面ラベル, 選択肢ラベル) から、場面と選択肢の定義を探す（解説用）。"""
    for n in SCENARIOS[scenario_id]["nodes"].values():
        if n.get("stage") == stage:
            for c in n.get("choices", []):
                if c["label"] == label:
                    return n, c
    return None, None


def applied_turning_points():
    """この挑戦で実際に通った「分かれ目」の一覧を返す（解説用）。"""
    tps = []
    if ss.scenario == "game":
        # シナリオ3：個人情報を答えた場面が、そのまま分かれ目
        for stage, label in ss.history:
            n, c = find_choice("game", stage, label)
            if c is not None and c.get("info"):
                tps.append({
                    "title": f"{n.get('topic', '個人情報')}を答えた場面",
                    "what": (
                        f"「{c.get('info_item', '個人情報')}」を答えました。"
                        "その場では小さな情報でも、集まると組み合わさってしまいます。"
                    ),
                    "better": n.get("better", ""),
                    "alt": n.get("alt", ""),
                })
    else:
        hist_labels = [label for _, label in ss.history]
        for tp in SCENARIOS[ss.scenario].get("turning_points", []):
            if any(label in hist_labels for label in tp["labels"]):
                tps.append(tp)
    return tps


def is_turning_point(stage, label):
    """その選択が「分かれ目」だったかどうか（履歴再生の印用）。"""
    if ss.scenario == "game":
        _, c = find_choice("game", stage, label)
        return c is not None and bool(c.get("info"))
    for tp in SCENARIOS[ss.scenario].get("turning_points", []):
        if label in tp["labels"]:
            return True
    return False


# ============================================================
# v4：解説画面のビジュアル部品
# ============================================================
def danger_percent():
    """危険度ゲージの値（0〜100）。結果と、渡した情報の数から決める。"""
    if ss.scenario == "game":
        return {0: 10, 1: 55}.get(ss.info_count, 100)
    return {"trap": 100, "caution": 65, "safe": 20}.get(ss.outcome, 20)


def danger_label(pct):
    if pct >= 80:
        return "とても高い"
    if pct >= 50:
        return "高い"
    return "低め"


def render_timeline():
    """選択履歴をタイムラインで再現する（分かれ目に★、最後に結末と危険度）。"""
    items = []
    for i, (stage, label) in enumerate(ss.history, start=1):
        star = is_turning_point(stage, label)
        cls = "tl-item star" if star else "tl-item"
        dot = "★" if star else str(i)
        badge = '<div class="tl-badge">★ ここが分かれ目</div>' if star else ""
        items.append(
            f'<div class="{cls}"><div class="tl-dot">{dot}</div>'
            f'<div class="tl-card"><div class="tl-stage">{_html.escape(stage)}</div>'
            f'<div class="tl-choice">{_html.escape(label)}</div>{badge}</div></div>'
        )
    end_label = outcome_display_label(ss.outcome)
    items.append(
        '<div class="tl-item end"><div class="tl-dot">🏁</div>'
        '<div class="tl-card"><div class="tl-stage">結末</div>'
        f'<div class="tl-choice">{end_label}</div></div></div>'
    )
    st.markdown(f'<div class="tl">{"".join(items)}</div>', unsafe_allow_html=True)
    pct = danger_percent()
    color = "#dc2626" if pct >= 80 else ("#d97706" if pct >= 50 else "#128a5c")
    st.markdown(
        f"**危険度： {danger_label(pct)}**"
        f'<div class="gauge-track"><div class="gauge-fill" '
        f'style="width:{pct}%;background-color:{color}"></div></div>',
        unsafe_allow_html=True,
    )


GAME_INFO_TOPICS = ["学校の名前", "住んでいる町", "最寄り駅", "部活と帰り道"]


def render_game_combo():
    """シナリオ3：集まった情報がどう組み合わさるかの図解。"""
    got_names = [item.split("（")[0] for item in ss.info_items]
    chips = []
    for i, topic in enumerate(GAME_INFO_TOPICS):
        if i:
            chips.append('<span class="combo-plus">＋</span>')
        if topic in got_names:
            chips.append(f'<span class="chip got">✅ {topic}</span>')
        else:
            chips.append(f'<span class="chip safe">{topic}（答えていない）</span>')
    st.markdown(f'<div class="combo">{"".join(chips)}</div>', unsafe_allow_html=True)
    st.markdown("⬇ **組み合わさると…**")
    if ss.info_count >= 2:
        result = "学校も、通学の様子も、ほぼ特定できる状態になってしまいました"
        cls = "combo-result"
    elif ss.info_count == 1:
        result = ("まだ特定はされませんでした。でも、あと1つ集まると、"
                  "組み合わさってしまうところでした")
        cls = "combo-result"
    else:
        result = "タロウには何も分かりませんでした。その慎重さが、あなたを守りました"
        cls = "combo-result ok"
    st.markdown(f'<div class="{cls}">{result}</div>', unsafe_allow_html=True)


def render_photo_combo():
    """シナリオ1：写真の背景＋返信が組み合わさる図解（罠・間一髪のときだけ）。"""
    if ss.ending_node == "end_trap":
        reply_chip = "返信「うん、家からバスですぐだよ」"
        result = "遊びに行く場所と、生活している場所のあたりが、はっきり分かってしまいました"
    elif ss.ending_node == "end_caution":
        reply_chip = "返信「うん、近所だよ〜」"
        result = "ぼかしたつもりでも、生活している場所を当てられてしまいました"
    else:
        return
    st.markdown(
        '<div class="combo">'
        '<span class="chip got">📷 写真の背景（わくわくランドの看板）</span>'
        '<span class="combo-plus">＋</span>'
        f'<span class="chip got">💬 {reply_chip}</span></div>'
        "⬇ **組み合わさると…**"
        f'<div class="combo-result">{result}</div>',
        unsafe_allow_html=True,
    )


# ============================================================
# v13：解説画面を「物語として追体験する」見せ方にする
# ------------------------------------------------------------
# 従来の解説は、文章（分かれ目カード＋「本当の世界だったら」の地の文）が
# 中心で、文字の壁になっていた。内容（物語・分かれ目の what／better／alt、
# real_world、要点）自体は変えず、見せ方だけを変える：
#   ・分かれ目は、その場面を各シナリオ自身のUI（Instagram風／X風／
#     フォートナイト風チャット）で再現し、短い注釈吹き出しを添える
#   ・「本当の世界だったら」は、各シナリオの画面の中で、吹き出しの
#     連なりとして読める形にする
# EXPLAIN_STORY_STYLE を False にすると、従来の文章版の解説に戻る
# （先生から指摘があった場合の切り戻し用。文章版のコードは残してある）。
# ============================================================
EXPLAIN_STORY_STYLE = True


def _exp_scene_head(tp, chosen_label):
    """分かれ目の見出し（★ ここが分かれ目＋場面名＋自分の選択）。"""
    st.markdown(
        '<div class="exp-scene-head"><span class="exp-star">★ ここが分かれ目</span>'
        f'{_html.escape(tp["title"])}'
        f'<span class="exp-chosen">あなたは「{_html.escape(chosen_label)}」を選びました</span>'
        "</div>",
        unsafe_allow_html=True,
    )


def _exp_note(kind, label, text):
    """場面に添える短い注釈吹き出し（何が危なかったか／どうすればよかったか）。"""
    cls = {"photo": "ig", "locked": "x", "game": "fn"}[ss.scenario]
    icon = "⚠️" if kind == "danger" else "✅"
    st.markdown(
        f'<div class="exp-note {cls} {kind}">'
        f'<div class="exp-note-label">{icon} {label}</div>'
        f"<div>{_html.escape(text)}</div></div>",
        unsafe_allow_html=True,
    )


def _exp_tp_notes(tp):
    """分かれ目データ（what／better／alt）を注釈吹き出し＋折りたたみで添える。"""
    _exp_note("danger", "何が危なかったか", tp["what"])
    if tp.get("better"):
        _exp_note("better", "どうすればよかったか", tp["better"])
    if tp.get("alt"):
        with st.expander("👀 別の選び方をしていたら…"):
            st.write(tp["alt"])


def _explain_photo_scene(tp):
    """写真シナリオの分かれ目場面を、Instagramの投稿画面で再現する。"""
    caption = "今日はみんなでわくわくランドに行ってきた！たのしかった〜✨"
    if any(label in tp["labels"] for label in
           ("そのまま投稿する", "顔にスタンプをつけて投稿する")):
        # 投稿した場面：投稿が公開され、友だちのコメントがついた画面
        ig_post_screen(
            PHOTO_CLOCKS.get("posted", "17:20"), caption,
            likes=12, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！わたしが撮った写真、よく撮れてるでしょ✨", "17:20"),
                ("⚽", "riku_55", "わくわくランドだね！ぼくも夏休みに行ったよ", "17:23"),
            ],
            web=True, compact=True,
        )
    else:
        # 知らない人のコメントに答えた場面：知らない人のコメントを強調した画面
        ig_post_screen(
            PHOTO_CLOCKS.get("stranger", "17:32"), caption,
            likes=26, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！楽しそう〜✨", "17:20"),
                ("🌷", "sakura_saku", "写真うまい！", "17:25"),
                ("🕶️", "tabibito88", "すごいいい写真！✨ もしかして地元の子？バスで来たの？", "17:32", True),
            ],
            web=True, compact=True,
        )


def _explain_locked_scene(tp):
    """鍵垢シナリオの分かれ目場面を、Xの画面で再現する。"""
    if "フォロワーだけだし、愚痴を書いちゃう" in tp["labels"]:
        # イライラを書いた場面：自分のポストとフォロワーの返信スレッド
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="3", reposts="0", likes="3", locked=True, big=True,
            detail_time="22:14 · フォロワーのみ",
        )
        inner += _x_post_html("🌸", "ゆい", "yui_chan", "22:16",
                              "それはひどいね…大丈夫？")
        inner += _x_post_html("💬", "みく", "miku_chan", "22:18",
                              "何があったか、今度聞くね")
        inner += _x_post_html("⚽", "りく", "riku_55", "22:21",
                              "えっ、何があったの？大丈夫？")
        x_detail_screen(LOCKED_CLOCKS.get("written", "22:16"), "ポスト", None, inner, web=True, compact=True)
    else:
        # 流出が分かった後の場面：翌朝、みくからのDMでスクショ流出を知る
        clock = LOCKED_CLOCKS.get("morning", "翌日 07:48")
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="4", reposts="0", likes="3", locked=True,
        )
        x_home_screen(clock, inner, tabs=False, fab=False, web=True, compact=True)
        x_dm_screen(
            clock, "みく", "miku_chan", "💬",
            [("other", "ねえ…これ、あなたの投稿じゃない？スクショが、他のクラスの子の"
              "ところにも回ってるみたい💦")],
            attachment=_x_shot_html(
                "（あなたの鍵アカ投稿のスクショ。鍵マークのついた画面が、"
                "そのまま写っています）"),
            time_divider="今日 07:48",
            web=True, compact=True,
        )


def _game_tp_entries():
    """ゲームシナリオで実際に通った分かれ目を (ノードID, ノード, 選択肢, tp) で返す。

    tp の中身（title／what／better／alt）の作り方は applied_turning_points と同じ。
    """
    entries = []
    nodes = SCENARIOS["game"]["nodes"]
    by_stage = {n.get("stage"): nid for nid, n in nodes.items() if n.get("stage")}
    for stage, label in ss.history:
        n, c = find_choice("game", stage, label)
        if c is not None and c.get("info"):
            tp = {
                "title": f"{n.get('topic', '個人情報')}を答えた場面",
                "what": (
                    f"「{c.get('info_item', '個人情報')}」を答えました。"
                    "その場では小さな情報でも、集まると組み合わさってしまいます。"
                ),
                "better": n.get("better", ""),
                "alt": n.get("alt", ""),
            }
            entries.append((by_stage.get(stage), n, c, tp))
    return entries


def _explain_game_scene(node_id, node, choice):
    """ゲームシナリオの分かれ目場面を、パーティーチャットで再現する。"""
    lines = [
        _fn_other("タロウ🎮", node.get("time", ""), node.get("ask", "")),
        _fn_me(node.get("time", ""), choice.get("reply", choice["label"])),
        _fn_sys("⚠ ここが分かれ目でした"),
    ]
    st.markdown(_fn_frame("match", "".join(lines), node_id),
                unsafe_allow_html=True)


def _explain_intro(tps):
    """解説の冒頭で、結果を後から明かす「実は…」の導入（v14）。

    結末画面では判定を出さない代わりに、ここで初めて、自分がしていた
    危ない行動と、その結果どうなっていたかを告白する形で伝える。
    表示だけの変更で、outcome 判定・危険度・ログには一切触れない。
    """
    cls = {"photo": "ig", "locked": "x", "game": "fn"}[ss.scenario]
    did = []
    if ss.scenario == "game":
        did = [f"タロウに「{item.split('（')[0]}」を答えたこと"
               for item in ss.info_items]
    else:
        hist_labels = [label for _, label in ss.history]
        for tp in tps:
            chosen = next((label for label in tp["labels"] if label in hist_labels),
                          tp["labels"][0])
            did.append(f"「{tp['title']}」で『{chosen}』を選んだこと")
    if ss.outcome == "trap":
        head = "実は…あなたは、アウトでした"
        body = ("物語の中で起きたことは、偶然ではありません。"
                "あなたの選んだ行動が、そのまま結果につながったのです。")
    elif ss.outcome == "caution":
        head = "実は…間一髪でした"
        body = ("大きな被害にはなりませんでしたが、あと少しで、"
                "取り返しのつかないことになるところでした。")
    elif did:
        head = "実は…危ない場面がありました"
        body = ("途中の分かれ目には危ない場面がありましたが、"
                "あなたは上手に避けることができました。")
    else:
        head = "実は…今回の道は、最後まで安全でした"
        body = "危ない行動をせずに進めました。その慎重さが、あなたを守りました。"
    did_html = ""
    if did:
        items = "".join(
            f'<div class="exp-intro-item">・{_html.escape(d)}</div>' for d in did)
        did_html = f'<div class="exp-intro-did">あなたがしていたこと：</div>{items}'
    st.markdown(
        f'<div class="exp-intro {cls}">'
        f'<div class="exp-intro-head">{head}</div>'
        f"<div>{body}</div>"
        f"{did_html}"
        '<div class="exp-intro-foot">どうしてそうなったのか、'
        "このあと一緒に振り返りましょう。</div></div>",
        unsafe_allow_html=True,
    )


def render_explain_turning_points_story(tps):
    """分かれ目だった場面を、各シナリオの画面で再現しながら振り返る（v13）。"""
    if not tps:
        st.write("今回の道では、大きな分かれ目はありませんでした。"
                 "その慎重さが、あなたを守りました。")
        return
    if ss.scenario == "photo":
        st.image(PHOTO_ZOOM_IMG,
                 caption="写真の背景を拡大すると…わくわくランドの看板の文字がはっきり読めてしまいます",
                 use_container_width=True)
    if ss.scenario == "game":
        for node_id, node, choice, tp in _game_tp_entries():
            _exp_scene_head(tp, choice["label"])
            _explain_game_scene(node_id, node, choice)
            _exp_tp_notes(tp)
        return
    hist_labels = [label for _, label in ss.history]
    for tp in tps:
        chosen = next((label for label in tp["labels"] if label in hist_labels),
                      tp["labels"][0])
        _exp_scene_head(tp, chosen)
        if ss.scenario == "photo":
            _explain_photo_scene(tp)
        else:
            _explain_locked_scene(tp)
        _exp_tp_notes(tp)


def render_explain_real_world_story(sc):
    """「本当の世界だったら」を、各シナリオの画面の中で吹き出しの連なりで見せる（v13）。

    文章（real_world）自体は変えず、段落ごとに吹き出しへ分けて表示するだけ。
    """
    paras = [p for p in sc["real_world"].split("\n\n") if p.strip()]
    if ss.scenario == "photo":
        ig_dm_screen("解説", "本当の世界だったら", "ふりかえり", "📖",
                     [("other", p) for p in paras], web=True, compact=True)
    elif ss.scenario == "locked":
        x_dm_screen("解説", "本当の世界だったら", "furikaeri", "📖",
                    [("other", p) for p in paras], web=True, compact=True)
    else:
        lines = [_fn_other("📖 ナレーション", "", p) for p in paras]
        st.markdown(_fn_frame("after", "".join(lines)), unsafe_allow_html=True)


# ============================================================
# サイドバー：常時ナビゲーション（ID入力後の全画面で表示）
# ============================================================
if ss.user_id:
    with st.sidebar:
        st.markdown(f"### あなたのID：{ss.user_id}")
        if ss.scenario is not None:
            st.caption(f"挑戦中：{SCENARIOS[ss.scenario]['title']}")
        if st.button("シナリオ選択に戻る", key="nav_to_select", use_container_width=True):
            reset_run_state()
            ss.screen = "select"
            st.rerun()
        if st.button("トップ（ID入力画面）に戻る", key="nav_to_top", use_container_width=True):
            reset_run_state()
            ss.user_id = ""
            ss.screen = "id"
            st.rerun()
        st.caption("※物語の途中で戻ると、その挑戦は終わります（記録は残ります）。")


# ============================================================
# 演出用の表示ヘルパー（スマホアプリ風の見せ方）
# ============================================================
# シナリオ1の写真はAI生成の遊園地写真（看板「わくわくランド」、assets/ig_station.jpg）。
# ファイル読み込みエラーを避けるためコードに埋め込む（assetsフォルダ不要）
import base64 as _b64
_PHOTO_B64 = (
    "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"
)
_PHOTO_ZOOM_B64 = (
    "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"
)
PHOTO_IMG = _b64.b64decode(_PHOTO_B64)
PHOTO_ZOOM_IMG = _b64.b64decode(_PHOTO_ZOOM_B64)


def app_header(app_name, clock, color):
    """スマホアプリのヘッダー風バー。"""
    st.markdown(
        f'<div class="phone-head" style="background-color:{color}">'
        f"<span>📱 {app_name}</span><span>{clock}　🔔　🔋</span></div>",
        unsafe_allow_html=True,
    )


def story_box(text):
    st.markdown(f'<div class="story">{text}</div>', unsafe_allow_html=True)


def post_card(head, meta, body, foot=""):
    foot_html = f'<div class="post-foot">{foot}</div>' if foot else ""
    body_html = f"\n{body}" if body else ""
    st.markdown(
        f'<div class="post-card"><span class="post-head">{head}</span>　'
        f'<span class="post-meta">{meta}</span>{body_html}{foot_html}</div>',
        unsafe_allow_html=True,
    )


def notify_bar(text):
    st.markdown(f'<div class="notify">🔔 {text}</div>', unsafe_allow_html=True)


def chat_bubble(role, name, avatar, time, text, read=False):
    """チャット/コメントの吹き出し（名前・時刻つき、自分の発言には既読表示）。"""
    with st.chat_message(role, avatar=avatar):
        st.markdown(f"**{name}**　<span style='opacity:.6'>{time}</span>",
                    unsafe_allow_html=True)
        st.markdown(text)
        if read:
            st.caption(f"既読 {time}")


# ---------- シナリオ1（写真）：Instagram風スマホ画面（v7・表示レイヤー） ----------
# 物語の本文・選択肢・記録まわりには触れず、場面の「見た目」だけを
# Instagram風のスマホ画面として描くための部品。

_IG_SVG_HEART = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.6l-1-1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21.2l7.8-7.8 1-1a5.5 5.5 0 0 0 0-7.8z"/></svg>'
)
_IG_SVG_COMMENT = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>'
)
_IG_SVG_SEND = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<line x1="22" y1="2" x2="11" y2="13"/>'
    '<path d="M22 2 15 22l-4-9-9-4z"/></svg>'
)
_IG_SVG_BOOKMARK = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>'
)
_IG_SVG_PLUS = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="5"/>'
    '<line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/></svg>'
)
_IG_SVG_PHONE = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg>'
)
_IG_SVG_VIDEO = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<polygon points="23 7 16 12 23 17 23 7"/>'
    '<rect x="1" y="5" width="15" height="14" rx="2"/></svg>'
)
_IG_SVG_MIC = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>'
    '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/>'
    '<line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>'
)
_IG_SVG_IMAGE = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="2"/>'
    '<circle cx="8.5" cy="8.5" r="1.5"/>'
    '<polyline points="21 15 16 10 5 21"/></svg>'
)
_IG_SVG_SMILE = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="10"/>'
    '<path d="M8 14s1.5 2 4 2 4-2 4-2"/>'
    '<line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>'
)
_IG_SVG_SEARCH = (
    '<svg class="ig-icon sm" viewBox="0 0 24 24" fill="none" stroke="#8a8a8a" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="11" cy="11" r="7"/>'
    '<line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
)
_IG_SVG_HOME = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 10.8 12 3l9 7.8"/>'
    '<path d="M5.5 9.3V21h13V9.3"/>'
    '<path d="M9.5 21v-6h5v6"/></svg>'
)
_IG_SVG_SEARCH_DARK = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="11" cy="11" r="7"/>'
    '<line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
)
_IG_SVG_REELS = (
    '<svg class="ig-icon" viewBox="0 0 24 24" fill="none" stroke="#111" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="2.5" y="3" width="19" height="18" rx="4"/>'
    '<path d="M2.5 8.5h19"/><path d="M8.2 3l3.4 5.5M15.2 3l3.4 5.5"/>'
    '<path d="M10.2 12.1v4.8l4.4-2.4z" fill="#111" stroke="none"/></svg>'
)


def _ig_bottom_nav():
    """スマホ枠下部のナビゲーションバー（ホーム／検索／リール／ハート／プロフィール、装飾）。"""
    return (
        '<div class="ig-bottomnav">'
        + _IG_SVG_HOME + _IG_SVG_SEARCH_DARK + _IG_SVG_REELS + _IG_SVG_HEART
        + '<span class="ig-nav-ava">🙂</span></div>'
    )


def _ig_status_bar(clock):
    """スマホ画面上部のステータスバー（時刻・5G・電池）。"""
    return (
        f'<div class="ig-status"><span>{clock}</span>'
        '<span class="ig-status-icons"><span>5G</span><span>🔋</span></span></div>'
    )


def _ig_station_svg():
    """投稿写真のイラスト（遊園地で撮った写真。背景に「わくわくランド」の看板が見える）。"""
    return (
        '<svg viewBox="0 0 400 400" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="遊園地で撮った写真のイラスト">'
        '<defs><linearGradient id="igsky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#8ec9ee"/><stop offset="1" stop-color="#e8f6ff"/>'
        '</linearGradient></defs>'
        '<rect x="0" y="0" width="400" height="400" fill="url(#igsky)"/>'
        '<circle cx="52" cy="52" r="24" fill="#ffd94d"/>'
        '<ellipse cx="312" cy="55" rx="46" ry="14" fill="#ffffff" opacity="0.85"/>'
        '<ellipse cx="98" cy="90" rx="38" ry="11" fill="#ffffff" opacity="0.7"/>'
        '<rect x="0" y="270" width="400" height="130" fill="#8fce6e"/>'
        '<rect x="120" y="330" width="160" height="70" fill="#d9c49a"/>'
        '<rect x="20" y="200" width="12" height="80" fill="#7a5a3a"/>'
        '<circle cx="26" cy="180" r="34" fill="#57a773"/>'
        '<rect x="362" y="190" width="12" height="90" fill="#7a5a3a"/>'
        '<circle cx="368" cy="168" r="30" fill="#57a773"/>'
        '<rect x="296" y="238" width="10" height="52" fill="#3f7fbf"/>'
        '<polygon points="306,238 372,290 372,306 306,262" fill="#f7b731"/>'
        '<rect x="288" y="228" width="26" height="10" rx="3" fill="#3f7fbf"/>'
        '<rect x="118" y="196" width="10" height="86" fill="#7a5a3a"/>'
        '<rect x="272" y="196" width="10" height="86" fill="#7a5a3a"/>'
        '<rect x="96" y="128" width="208" height="72" rx="8" fill="#c8a165" stroke="#7a5a3a" stroke-width="4"/>'
        '<text x="200" y="176" font-size="34" font-weight="bold" fill="#3a2a18" text-anchor="middle">わくわくランド</text>'
        '<rect x="36" y="308" width="72" height="10" rx="3" fill="#a9805a"/>'
        '<rect x="44" y="318" width="8" height="18" fill="#7a5a3a"/>'
        '<rect x="92" y="318" width="8" height="18" fill="#7a5a3a"/>'
        '<rect x="189" y="330" width="10" height="34" fill="#3a4a5a"/>'
        '<rect x="203" y="330" width="10" height="36" fill="#3a4a5a"/>'
        '<rect x="172" y="272" width="58" height="62" rx="10" fill="#d43d4d"/>'
        '<rect x="172" y="272" width="58" height="20" rx="10" fill="#b92f3e"/>'
        '<rect x="196" y="284" width="10" height="14" rx="3" fill="#f2c094"/>'
        '<circle cx="201" cy="252" r="20" fill="#4a3226"/>'
        '<path d="M181 252 a20 20 0 0 0 40 0 l0 8 a20 12 0 0 1 -40 0 z" fill="#f2c094"/>'
        '</svg>'
    )


_IG_STATION_PHOTO_CACHE = None


def _ig_station_photo_html():
    """投稿写真（実写風画像 assets/ig_station.jpg）を base64 埋め込みの <img> で返す。

    Streamlit Cloud でも確実に表示できるよう、ファイル参照ではなく
    data URI で埋め込む。画像が読み込めない場合は SVG イラストに
    フォールバックする。
    """
    global _IG_STATION_PHOTO_CACHE
    if _IG_STATION_PHOTO_CACHE is None:
        try:
            import base64 as _b64mod

            _path = os.path.join(BASE_DIR, "assets", "ig_station.jpg")
            with open(_path, "rb") as _f:
                _data = _b64mod.b64encode(_f.read()).decode("ascii")
            _IG_STATION_PHOTO_CACHE = (
                '<img src="data:image/jpeg;base64,' + _data + '" '
                'alt="遊園地で撮った写真" />'
            )
        except Exception:
            _IG_STATION_PHOTO_CACHE = ""
    if _IG_STATION_PHOTO_CACHE:
        return _IG_STATION_PHOTO_CACHE
    return _ig_station_svg()


_IG_STRANGER_AVATAR_CACHE = None


def _ig_stranger_avatar_html():
    """tabibito88（知らない人）のプロフィール写真を base64 埋め込みの <img> で返す。

    いかにも怪しいアイコンに見えないよう、自然な人物写真
    （components/ig_photo/stranger.jpg）を使う。投稿写真と同じく
    data URI で埋め込む。読み込めない場合は空文字を返し、
    呼び出し側は従来の絵文字アイコンのままにする。
    """
    global _IG_STRANGER_AVATAR_CACHE
    if _IG_STRANGER_AVATAR_CACHE is None:
        try:
            import base64 as _b64mod

            _path = os.path.join(
                BASE_DIR, "components", "ig_photo", "stranger.jpg")
            with open(_path, "rb") as _f:
                _data = _b64mod.b64encode(_f.read()).decode("ascii")
            _IG_STRANGER_AVATAR_CACHE = (
                '<img src="data:image/jpeg;base64,' + _data + '" alt="" />'
            )
        except Exception:
            _IG_STRANGER_AVATAR_CACHE = ""
    return _IG_STRANGER_AVATAR_CACHE


def _ig_comment_rows(comments):
    """コメント行のHTMLを組み立てる。comments は (アバター絵文字, ユーザー名, 本文, 時刻[, 警告フラグ])。"""
    rows = []
    for c in comments:
        avatar, user, text, time = c[0], c[1], c[2], c[3]
        alert = " alert" if len(c) > 4 and c[4] else ""
        if user == "tabibito88":
            # 知らない人のアイコンだけは自然なプロフィール写真にする
            # （写真は .ig-ava の丸枠いっぱいに重なって表示される）
            _img = _ig_stranger_avatar_html()
            if _img:
                avatar = avatar + _img
        rows.append(
            f'<div class="ig-comment{alert}"><span class="ig-ava">{avatar}</span>'
            f'<span><b>{_html.escape(user)}</b> {_html.escape(text)}'
            f'<span class="tm">{time}</span></span></div>'
        )
    return "".join(rows)


def _ig_web_nav():
    """Instagram Web版の左ナビ列（広い幅でのみCSSで表示される装飾）。"""
    return (
        '<div class="igw-nav">'
        '<div class="igw-logo">Instagram</div>'
        '<div class="igw-navitem active">' + _IG_SVG_HOME + "<span>ホーム</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_SEARCH + "<span>検索</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_REELS + "<span>リール</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_SEND + "<span>メッセージ</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_HEART + "<span>お知らせ</span></div>"
        '<div class="igw-navitem">' + _IG_SVG_PLUS + "<span>作成</span></div>"
        '<div class="igw-navitem"><span class="ig-ava">🙂</span><span>プロフィール</span></div>'
        "</div>"
    )


def _ig_web_aside():
    """Instagram Web版の右おすすめ列（広い幅でのみ表示される装飾）。"""
    return (
        '<div class="igw-aside">'
        '<div class="igw-profile"><span class="ig-ava big">🙂</span>'
        '<div class="who"><b>sora_photo</b><div style="color:#8a8a8a;font-size:0.85rem">そら</div></div>'
        '<span class="follow" style="margin-left:auto;color:#0095f6;font-size:0.82rem;font-weight:700">切り替える</span></div>'
        '<div class="igw-sug-head"><span>おすすめ</span><span>すべて見る</span></div>'
        '<div class="igw-sug"><span class="ig-ava">🌸</span><div class="who"><b>yui_chan</b><div>フォロワー：riku_55</div></div><span class="follow">フォローする</span></div>'
        '<div class="igw-sug"><span class="ig-ava">🌷</span><div class="who"><b>sakura_saku</b><div>フォロワー：yui_chan</div></div><span class="follow">フォローする</span></div>'
        '<div class="igw-sug"><span class="ig-ava">⚽</span><div class="who"><b>riku_55</b><div>おすすめ</div></div><span class="follow">フォローする</span></div>'
        '<div class="igw-foot">この画面は練習用の再現です<br>実際のInstagramではありません</div>'
        "</div>"
    )


def _ig_wrap_web(phone_html, compact=False):
    """スマホ枠をWeb版レイアウト（左ナビ＋中央列＋右おすすめ列）で包む。

    狭い幅ではラッパーが display:contents になり、従来のスマホ版の
    見た目のままになる。広い幅でのみWeb版の配置になる（CSS側で切替）。

    compact=True（解説など狭いコンテナ内での再現用）の場合は、ビューポート
    幅によらず「アイコンのみの細いナビ列＋フィード列」の2列に固定する
    専用クラスを付ける（コンテナが狭いのに3列が発動して潰れるのを防ぐ）。
    """
    cls = "igw igw-compact" if compact else "igw"
    return f'<div class="{cls}">' + _ig_web_nav() + phone_html + _ig_web_aside() + "</div>"


def ig_post_screen(clock, caption, likes=None, comments=(), draft=False, post_time="17:05",
                   web=False, compact=False):
    """Instagramの投稿画面風に、写真・キャプション・コメントをスマホ枠で表示する。"""
    if draft:
        likes_html = '<div class="ig-draft">下書き ・ まだ投稿していません</div>'
        sub_html = "下書き ・ フォロワー 58人"
    else:
        likes_html = f'<div class="ig-likes">いいね！{likes}件</div>'
        sub_html = "フォロワー 58人"
    comments_html = ""
    if comments:
        comments_html = (
            '<div class="ig-comments">' + _ig_comment_rows(comments) + "</div>"
            '<div class="ig-addcomment"><span class="ig-ava">🙂</span><span>コメントを追加…</span></div>'
        )
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-topbar"><span class="ig-logo">Instagram</span>'
        + '<span class="ig-top-icons">' + _IG_SVG_PLUS + _IG_SVG_HEART
        + _IG_SVG_SEND + '</span></div>'
        + '<div class="ig-profile"><div class="ig-avatar"><span>🙂</span></div>'
        + '<div><div class="ig-username">sora_photo</div>'
        + f'<div class="ig-sub">{sub_html}</div></div>'
        + '<div class="ig-dots">•••</div></div>'
        + '<div class="ig-photo">' + _ig_station_photo_html() + "</div>"
        + '<div class="ig-actions">' + _IG_SVG_HEART + _IG_SVG_COMMENT + _IG_SVG_SEND
        + '<span class="ig-spacer"></span>' + _IG_SVG_BOOKMARK + "</div>"
        + likes_html
        + f'<div class="ig-caption"><b>sora_photo</b> {_html.escape(caption)}</div>'
        + comments_html
        + f'<div class="ig-posttime">{post_time}</div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(_ig_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def ig_comments_screen(clock, comments):
    """Instagramのコメント欄だけをスマホ枠で表示する（結末画面用）。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-comment-head">コメント</div>'
        + '<div class="ig-comments">' + _ig_comment_rows(comments) + "</div>"
        + '<div class="ig-addcomment"><span class="ig-ava">🙂</span><span>コメントを追加…</span></div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def ig_dm_screen(clock, name, sub, avatar, messages, time_divider=None, web=False,
                 compact=False):
    """InstagramのDM画面風に、吹き出しでメッセージを表示する。messages は (\"other\"/\"me\", 本文)。"""
    rows = []
    for who, text in messages:
        if who == "me":
            rows.append(
                f'<div class="ig-msg-row"><div class="ig-msg me">{_html.escape(text)}</div></div>'
            )
        else:
            rows.append(
                f'<div class="ig-msg-row"><span class="ig-ava">{avatar}</span>'
                f'<div class="ig-msg">{_html.escape(text)}</div></div>'
            )
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-dm-head"><span class="ig-back">‹</span>'
        + f'<div class="ig-avatar sm plain"><span>{avatar}</span></div>'
        + f'<div><div class="ig-username">{_html.escape(name)}</div>'
        + f'<div class="ig-sub">{_html.escape(sub)}</div></div>'
        + '<span class="ig-dm-head-icons">' + _IG_SVG_PHONE + _IG_SVG_VIDEO + '</span></div>'
        + '<div class="ig-dm-body">'
        + (f'<div class="ig-time-divider">{_html.escape(time_divider)}</div>' if time_divider else "")
        + "".join(rows) + "</div>"
        + '<div class="ig-dm-input"><span>メッセージ…</span>'
        + '<span class="ig-input-icons">' + _IG_SVG_MIC + _IG_SVG_IMAGE + _IG_SVG_SMILE + '</span></div>'
        + "</div>"
    )
    st.markdown(_ig_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def ig_dm_list_screen(clock, web=False, compact=False):
    """InstagramのDM一覧風に、知らないアカウントからの未読メッセージを表示する。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-dm-list-head"><span class="ig-username" style="font-size:1.15rem">sora_photo ▾</span>'
        + '<span class="ig-top-icons">' + _IG_SVG_PLUS + "</span></div>"
        + '<div class="ig-search">' + _IG_SVG_SEARCH + '　検索</div>'
        + '<div class="ig-dm-row unread"><span class="ig-ava big">👤</span>'
        + '<div><div class="ig-username">知らないアカウント</div>'
        + '<div class="prev">新しいメッセージが届いています ・ 16:40</div></div>'
        + '<span class="ig-unread-dot"></span></div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(_ig_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


# ---------- v8: 写真シナリオの選択肢をInstagram風にする（表示のみ） ----------
# 選択肢ボタン自体は従来のStreamlitボタンのまま（ラベル＝ログ記録に使うため不変）。
# ここでは「ページ背景＋ボタン見た目」のCSSと、場面の文脈に合わせた
# 入力欄風バーの装飾だけを差し込む。
_IG_CHOICE_CONTEXTS = {
    "start": "post",        # 場面1：投稿前の操作
    "posted": "comment",    # 場面2：コメントへの返信
    "friends": "comment",   # 場面3：コメントへの返信
    "stranger": "comment",  # 場面4：知らない人のコメントへの返信
    "after_vague": "dm",    # 場面5：DMが届いた場面
}

_IG_CHOICE_CSS_COMMON = (
    '[data-testid="stAppViewContainer"] { background-color: rgba(127, 127, 127, 0.05); }'
    '[data-testid="stAppViewContainer"] .stButton { max-width: 400px; margin: 0.4rem auto; }'
    '[data-testid="stAppViewContainer"] .stButton > button {'
    ' font-size: 1.08rem; font-weight: 600; padding: 0.62rem 1.1rem;'
    ' white-space: normal; height: auto; text-align: left; line-height: 1.5;'
    ' transition: background-color 0.15s ease, border-color 0.15s ease,'
    ' color 0.15s ease, transform 0.1s ease; }'
    '[data-testid="stAppViewContainer"] .stButton > button:active {'
    ' transform: scale(0.985); }'
)
_IG_CHOICE_CSS_BY_CONTEXT = {
    # 投稿画面の操作：白地＋細枠のリスト風ボタン
    "post": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #111111;'
        ' border: 1.5px solid #dbdbdb; border-radius: 12px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #0095f6; color: #0095f6; background-color: #ffffff; }'
    ),
    "plain": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #111111;'
        ' border: 1.5px solid #dbdbdb; border-radius: 12px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #0095f6; color: #0095f6; background-color: #ffffff; }'
    ),
    # コメント返信：入力欄の下に並ぶ返信候補チップ風ボタン
    "comment": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #efefef; color: #111111;'
        ' border: 1.5px solid #efefef; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' background-color: #e2f0fd; border-color: #0095f6; color: #111111; }'
    ),
    # DM：メッセージ入力欄まわりの候補風ボタン
    "dm": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #111111;'
        ' border: 1.5px solid #dbdbdb; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #962fbf; color: #962fbf; background-color: #ffffff; }'
    ),
}


def _ig_choice_style(context):
    """写真シナリオ画面用に、背景と選択肢ボタンの見た目をInstagram風にするCSSを差し込む。"""
    css = _IG_CHOICE_CSS_COMMON + _IG_CHOICE_CSS_BY_CONTEXT.get(
        context, _IG_CHOICE_CSS_BY_CONTEXT["plain"])
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _ig_simple_button_style():
    """結末・「その後」画面の次へ進むボタンを、スマホ枠と同じ幅のInstagram風ボタンにする。"""
    _ig_choice_style("post")


def _ig_choice_bar(context):
    """選択肢ボタンの上に、場面の文脈に合わせた入力欄風バーを表示する（装飾）。"""
    if context == "post":
        st.markdown(
            '<div class="ig-sharebar"><span>‹　新規投稿</span>'
            '<span class="share">シェア</span></div>',
            unsafe_allow_html=True,
        )
    elif context == "comment":
        st.markdown(
            '<div class="ig-choicebar"><span class="ph">'
            '<span class="ig-ava">🙂</span>コメントを追加…</span>'
            '<span class="ig-input-icons">' + _IG_SVG_SMILE + "</span></div>",
            unsafe_allow_html=True,
        )
    elif context == "dm":
        st.markdown(
            '<div class="ig-choicebar"><span class="ph">メッセージ…</span>'
            '<span class="ig-input-icons">'
            + _IG_SVG_MIC + _IG_SVG_IMAGE + _IG_SVG_SMILE + "</span></div>",
            unsafe_allow_html=True,
        )


# ---------- シナリオ1（写真）：SNS投稿モック ----------
PHOTO_CLOCKS = {
    "start": "17:02",
    "posted": "17:20",
    "friends": "17:26",
    "stranger": "17:32",
}


def render_photo_play(node_id, node):
    clock = PHOTO_CLOCKS.get(node_id, "3日後 16:40")
    story_box(node["text"])
    st.write("")
    caption = "今日はみんなでわくわくランドに行ってきた！たのしかった〜✨"
    if node_id == "start":
        # 場面1：投稿前の下書きを、Instagramの投稿画面風スマホ枠で表示する
        ig_post_screen(clock, caption, draft=True, web=True)
    elif node_id == "posted":
        notify_bar("あなたの投稿に、いいねとコメントがつきました")
        ig_post_screen(
            clock, caption, likes=12, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！わたしが撮った写真、よく撮れてるでしょ✨", "17:20"),
                ("⚽", "riku_55", "わくわくランドだね！ぼくも夏休みに行ったよ", "17:23"),
            ],
            web=True,
        )
    elif node_id == "friends":
        notify_bar("いいねが増えています（♡ 12 → 21）")
        ig_post_screen(
            clock, caption, likes=21, post_time="17:05",
            comments=[
                ("🌷", "sakura_saku", "写真うまい！何で撮ったの？", "17:25"),
                ("🌸", "yui_chan", "わたしが撮ったんだよ〜📷　ほめてほめて！", "17:26"),
            ],
            web=True,
        )
    elif node_id == "stranger":
        ig_post_screen(
            clock, caption, likes=26, post_time="17:05",
            comments=[
                ("🌸", "yui_chan", "いい写真！楽しそう〜✨", "17:20"),
                ("🌷", "sakura_saku", "写真うまい！", "17:25"),
                ("🕶️", "tabibito88", "すごいいい写真！✨ もしかして地元の子？バスで来たの？", "17:32"),
            ],
            web=True,
        )
    elif node_id == "after_vague":
        # 場面5（ぼかし返信ルート）：知らないアカウントからDMが届いた場面
        ig_dm_list_screen(clock, web=True)
    # 選択肢ボタン（この後にメイン側で描画される）を、場面の文脈に合わせた
    # Instagram風の見た目にする（ボタン自体とラベルは従来のまま）
    _context = _IG_CHOICE_CONTEXTS.get(node_id, "plain")
    _ig_choice_style(_context)
    _ig_choice_bar(_context)


# ---------- v11: 写真シナリオを「Instagramの中で進める」カスタムコンポーネント ----------
# 従来描画は「地の文（story_box）＋Instagram風画面の貼り付け＋外側のStreamlit
# ボタン」で、Instagramの画面が貼ってあるだけに見えた。そこでプレイ中は、
# 物語も選択もスマホ枠の中で完結させる専用コンポーネント
# （components/ig_photo/）に画面仕様と選択肢を渡し、タップされた選択肢の
# インデックスだけを返してもらう。ログ記録と分岐は従来の choose() /
# append_log の経路をそのまま使う（選択肢ラベル・stage・結末ラベルは不変）。
# USE_IG_PHOTO_COMPONENT を False にすると従来描画（render_photo_play）に
# 戻る。コンポーネントを宣言できない場合も自動で従来描画にフォールバックする。
import streamlit.components.v1 as _components

USE_IG_PHOTO_COMPONENT = True

try:
    _IG_PHOTO_COMPONENT = _components.declare_component(
        "ig_photo",
        path=os.path.join(BASE_DIR, "components", "ig_photo"),
    )
except Exception:
    _IG_PHOTO_COMPONENT = None


def _ig_photo_screen_spec(node_id, node):
    """写真シナリオの現在ノードを、IGコンポーネント用の画面仕様（辞書）に変換する。

    表示内容（本文・コメント・いいね数など）は従来の render_photo_play と
    揃えてある。コンポーネント側はこの仕様をスマホ枠の中だけで描画する。
    """
    caption = "今日はみんなでわくわくランドに行ってきた！たのしかった〜✨"
    if node_id == "start":
        screen = {"type": "composer", "caption": caption}
        context = "post"
    elif node_id == "posted":
        screen = {
            "type": "post", "caption": caption, "likes": 12, "post_time": "17:05",
            "notify": "あなたの投稿に、いいねとコメントがつきました",
            "comments": [
                ["🌸", "yui_chan", "いい写真！わたしが撮った写真、よく撮れてるでしょ✨", "17:20"],
                ["⚽", "riku_55", "わくわくランドだね！ぼくも夏休みに行ったよ", "17:23"],
            ],
        }
        context = "comment"
    elif node_id == "friends":
        screen = {
            "type": "post", "caption": caption, "likes": 21, "post_time": "17:05",
            "notify": "いいねが増えています（♡ 12 → 21）",
            "comments": [
                ["🌷", "sakura_saku", "写真うまい！何で撮ったの？", "17:25"],
                ["🌸", "yui_chan", "わたしが撮ったんだよ〜📷　ほめてほめて！", "17:26"],
            ],
        }
        context = "comment"
    elif node_id == "stranger":
        screen = {
            "type": "post", "caption": caption, "likes": 26, "post_time": "17:05",
            "comments": [
                ["🌸", "yui_chan", "いい写真！楽しそう〜✨", "17:20"],
                ["🌷", "sakura_saku", "写真うまい！", "17:25"],
                ["🕶️", "tabibito88", "すごいいい写真！✨ もしかして地元の子？バスで来たの？", "17:32"],
            ],
        }
        context = "comment"
    elif node_id == "after_vague":
        screen = {"type": "dm_list"}
        context = "dm"
    else:
        # after_reply / after_quiet：現実の場面はストーリー風の全画面で見せる
        screen = {"type": "scene"}
        context = "scene"
    return {
        "node": node_id,
        "attempt": ss.attempt,
        "can_back": bool(ss.node_path),
        "stage": node.get("stage", ""),
        "text": node.get("text", ""),
        "clock": PHOTO_CLOCKS.get(node_id, "3日後 16:40"),
        "context": context,
        "screen": screen,
        "choices": [
            {"index": i, "label": c["label"]}
            for i, c in enumerate(node.get("choices", []))
        ],
    }


def render_photo_play_component(node_id, node):
    """写真シナリオのプレイ画面をIGコンポーネントで描画する。

    描画できたら True を返す（選択もコンポーネント内で処理される）。
    使えない場合は False を返し、呼び出し側が従来描画にフォールバックする。
    """
    if not USE_IG_PHOTO_COMPONENT or _IG_PHOTO_COMPONENT is None:
        return False
    spec = _ig_photo_screen_spec(node_id, node)
    value = _IG_PHOTO_COMPONENT(
        spec=spec, key=f"ig_photo_{ss.attempt}_{node_id}", default=None)
    if isinstance(value, dict) and value.get("node") == node_id \
            and value.get("attempt") == ss.attempt:
        # 同じタップが再レンダリングで二重にログ記録されないよう、
        # タップごとの nonce で一度だけ処理する
        nonce = value.get("nonce")
        done_nonces = ss.setdefault("ig_nonces", [])
        if value.get("back"):
            # 「前の場面に戻る」：ログは書かず、場面だけを巻き戻す
            if nonce and nonce not in done_nonces:
                done_nonces.append(nonce)
                go_back_one_scene()
            return True
        idx = value.get("choice_index")
        if nonce and nonce not in done_nonces \
                and isinstance(idx, int) and 0 <= idx < len(node["choices"]):
            done_nonces.append(nonce)
            choose(node["choices"][idx])  # ログ記録・分岐は従来どおり（内部で再描画）
    return True


def render_photo_ending():
    _ig_simple_button_style()
    if ss.ending_node == "end_trap":
        notify_bar("コメントがさらに増えています…")
        ig_comments_screen(
            "18:03",
            comments=[
                ("🕶️", "tabibito88", "やっぱり地元の子だね", "17:45"),
                ("👤", "dareka", "帰り道もだいたい分かるかも…", "17:52"),
                ("🌸", "yui_chan", "ねえ、大丈夫…？知らない人に声をかけられたって本当？", "18:03"),
            ],
        )
    elif ss.ending_node == "end_caution":
        notify_bar("知らないアカウントからメッセージが届きました")
        ig_dm_screen(
            "07:58", "知らないアカウント", "フォローしていないアカウント", "👤",
            [("other", "わくわくランドの近くの子だよね？写真、見たよ")],
            time_divider="今日 07:58",
        )


# ---------- シナリオ2（鍵垢）：X風スマホ画面（v9・表示レイヤー） ----------
# 物語の本文・選択肢・記録まわりには触れず、場面の「見た目」だけを
# X（旧Twitter）風のスマホ画面として描くための部品。
# 選択肢ボタン自体は従来のStreamlitボタンのまま（ラベル＝ログ記録に使うため不変）。

_X_SVG_REPLY = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>'
)
_X_SVG_REPOST = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<polyline points="17 1 21 5 17 9"/>'
    '<path d="M3 11V9a4 4 0 0 1 4-4h14"/>'
    '<polyline points="7 23 3 19 7 15"/>'
    '<path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>'
)
_X_SVG_HEART = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.6l-1-1a5.5 5.5 0 0 0-7.8 7.8l1 1L12 21.2l7.8-7.8 1-1a5.5 5.5 0 0 0 0-7.8z"/></svg>'
)
_X_SVG_VIEWS = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 3v18h18"/>'
    '<line x1="8" y1="17" x2="8" y2="11"/><line x1="13" y1="17" x2="13" y2="7"/>'
    '<line x1="18" y1="17" x2="18" y2="13"/></svg>'
)
_X_SVG_BOOKMARK = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>'
)
_X_SVG_SHARE = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M12 15V3"/><polyline points="7 8 12 3 17 8"/>'
    '<path d="M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7"/></svg>'
)
_X_SVG_HOME = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 10.8 12 3l9 7.8"/>'
    '<path d="M5.5 9.3V21h13V9.3"/>'
    '<path d="M9.5 21v-6h5v6"/></svg>'
)
_X_SVG_SEARCH = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="11" cy="11" r="7"/>'
    '<line x1="21" y1="21" x2="16.5" y2="16.5"/></svg>'
)
_X_SVG_BELL = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M18 8a6 6 0 1 0-12 0c0 7-3 8-3 8h18s-3-1-3-8"/>'
    '<path d="M13.7 20a2 2 0 0 1-3.4 0"/></svg>'
)
_X_SVG_MAIL = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#0f1419" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="2" y="4" width="20" height="16" rx="2"/>'
    '<path d="m22 7-10 6L2 7"/></svg>'
)
_X_SVG_SPARKLE = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="#0f1419">'
    '<path d="M12 3l1.9 5.8L20 10l-6.1 1.2L12 17l-1.9-5.8L4 10l6.1-1.2z"/></svg>'
)
_X_SVG_LOCK = (
    '<svg class="x-lock" viewBox="0 0 24 24" fill="#0f1419">'
    '<path d="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5zm-3 8V7a3 3 0 1 1 6 0v3H9z"/></svg>'
)
_X_SVG_FEATHER = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#ffffff" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20.24 12.24a6 6 0 0 0-8.49-8.49L5 10.5V19h8.5z"/>'
    '<line x1="16" y1="8" x2="2" y2="22"/><line x1="17.5" y1="15" x2="9" y2="15"/></svg>'
)
_X_SVG_IMAGE = (
    '<svg class="x-icon" viewBox="0 0 24 24" fill="none" stroke="#1d9bf0" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="2"/>'
    '<circle cx="8.5" cy="8.5" r="1.5"/>'
    '<polyline points="21 15 16 10 5 21"/></svg>'
)


def _x_status_bar(clock):
    """X風スマホ画面上部のステータスバー（時刻・5G・電池）。"""
    return (
        f'<div class="x-status"><span>{clock}</span>'
        '<span class="x-status-icons"><span>5G</span><span>🔋</span></span></div>'
    )


def _x_top_home():
    """Xのホーム画面の上部バー（自分のアイコン＋𝕏ロゴ＋スパークル）。"""
    return (
        '<div class="x-topbar"><span class="x-top-ava">🙂</span>'
        '<span class="x-logo">𝕏</span>'
        '<span class="x-top-side">' + _X_SVG_SPARKLE + "</span></div>"
    )


def _x_tabs():
    """Xのホーム画面のタブ（おすすめ／フォロー中）。"""
    return (
        '<div class="x-tabs"><span class="x-tab">おすすめ</span>'
        '<span class="x-tab active">フォロー中</span></div>'
    )


def _x_fab():
    """右下の投稿ボタン（＋）風の装飾。"""
    return '<div class="x-fab">' + _X_SVG_FEATHER + "</div>"


def _x_bottom_nav(badge_msg=False, badge_bell=None):
    """X風スマホ枠下部のナビゲーション（ホーム／検索／通知／メッセージ、装飾）。"""
    bell = (
        '<span class="x-nav-item">' + _X_SVG_BELL
        + (f'<span class="x-nav-badge">{badge_bell}</span>' if badge_bell else "")
        + "</span>"
    )
    mail = (
        '<span class="x-nav-item">' + _X_SVG_MAIL
        + ('<span class="x-nav-badge">1</span>' if badge_msg else "")
        + "</span>"
    )
    return (
        '<div class="x-bottomnav">' + _X_SVG_HOME + _X_SVG_SEARCH + bell + mail + "</div>"
    )


def _x_detail_head(title, sub=None):
    """Xの詳細画面の見出し（戻る矢印＋タイトル）。"""
    return (
        '<div class="x-detail-head"><span class="x-back">‹</span><div>'
        f'<div class="x-detail-title">{_html.escape(title)}</div>'
        + (f'<div class="x-detail-sub">{_html.escape(sub)}</div>' if sub else "")
        + "</div></div>"
    )


def _x_post_html(avatar, name, username, time, body, replies=None, reposts=None,
                 likes=None, views=None, locked=False, rt_on=False, like_on=False,
                 attach=None, alert=False, big=False, detail_time=None):
    """Xのポスト1件分のHTMLを返す（アイコン行つき）。"""
    lock = _X_SVG_LOCK if locked else ""
    rt_cls = "x-act on-rt" if rt_on else "x-act"
    like_cls = "x-act on-like" if like_on else "x-act"
    actions = (
        '<div class="x-actions">'
        f'<span class="x-act">{_X_SVG_REPLY}<span>{replies or ""}</span></span>'
        f'<span class="{rt_cls}">{_X_SVG_REPOST}<span>{reposts or ""}</span></span>'
        f'<span class="{like_cls}">{_X_SVG_HEART}<span>{likes or ""}</span></span>'
        f'<span class="x-act">{_X_SVG_VIEWS}<span>{views or ""}</span></span>'
        '<span class="x-act-set">' + _X_SVG_BOOKMARK + _X_SVG_SHARE + "</span></div>"
    )
    body_cls = "x-body big" if big else "x-body"
    time_html = f'<div class="x-post-time">{_html.escape(detail_time)}</div>' if detail_time else ""
    cls = "x-post alert" if alert else "x-post"
    return (
        f'<div class="{cls}"><span class="x-ava">{avatar}</span>'
        '<div class="x-post-main"><div class="x-name-row">'
        f'<span class="x-name">{_html.escape(name)}</span>' + lock
        + f'<span class="x-handle">@{_html.escape(username)} · {_html.escape(time)}</span>'
        '<span class="x-dots">•••</span></div>'
        f'<div class="{body_cls}">{_html.escape(body)}</div>'
        + (attach or "") + time_html + actions + "</div></div>"
    )


def _x_mini_post_html(avatar, name, username, time, body, locked=False):
    """引用・スクリーンショット用の小さいポスト表示（アクション行なし）。"""
    lock = _X_SVG_LOCK if locked else ""
    return (
        '<div class="x-name-row">'
        f'<span class="x-ava sm">{avatar}</span>'
        f'<span class="x-name">{_html.escape(name)}</span>' + lock
        + f'<span class="x-handle">@{_html.escape(username)} · {_html.escape(time)}</span></div>'
        f'<div class="x-body">{_html.escape(body)}</div>'
    )


def _x_shot_html(caption=None):
    """鍵アカ投稿のスクリーンショット（画像添付風）のHTMLを返す。"""
    inner = _x_mini_post_html(
        "🙂", "そらの裏アカ", "sora_ura", "22:14",
        "あいつ、ほんとにむかつく。もう知らない…💢", locked=True)
    cap = f'<div class="x-shot-cap">{_html.escape(caption)}</div>' if caption else ""
    return (
        '<div class="x-shot"><div class="x-shot-label">📷 スクリーンショット</div>'
        + inner + cap + "</div>"
    )


def _x_web_nav():
    """X Web版の左ナビ列（広い幅でのみCSSで表示される装飾）。"""
    return (
        '<div class="x-nav">'
        '<div class="x-nav-logo">𝕏</div>'
        '<div class="x-nav-item active">' + _X_SVG_HOME
        + '<span class="x-nav-label">ホーム</span></div>'
        '<div class="x-nav-item">' + _X_SVG_SEARCH
        + '<span class="x-nav-label">話題を検索</span></div>'
        '<div class="x-nav-item">' + _X_SVG_BELL
        + '<span class="x-nav-label">通知</span></div>'
        '<div class="x-nav-item">' + _X_SVG_MAIL
        + '<span class="x-nav-label">メッセージ</span></div>'
        '<div class="x-nav-item"><span class="x-top-ava">🙂</span>'
        + '<span class="x-nav-label">プロフィール</span></div>'
        '<div class="x-nav-postbtn">ポストする</div>'
        '<div class="x-nav-profile"><span class="x-ava sm">🙂</span>'
        '<span class="who"><span class="nm">そらの裏アカ</span><br>'
        '<span class="hd">@sora_ura</span></span></div>'
        "</div>"
    )


def _x_web_aside():
    """X Web版の右サイドバー（検索・トレンド・おすすめ、装飾）。"""
    return (
        '<div class="x-aside">'
        '<div class="x-aside-search">' + _X_SVG_SEARCH + "<span>検索</span></div>"
        '<div class="x-aside-box"><div class="x-aside-title">いまどうなってる？</div>'
        '<div class="x-aside-trend"><div class="cat">学校のトレンド</div>'
        '<div class="kw">#情報モラル</div><div class="cnt">1,204件のポスト</div></div>'
        '<div class="x-aside-trend"><div class="cat">テクノロジーのトレンド</div>'
        '<div class="kw">スクリーンショット</div><div class="cnt">8,932件のポスト</div></div>'
        '<div class="x-aside-trend"><div class="cat">学校のトレンド</div>'
        '<div class="kw">#鍵アカ</div><div class="cnt">2,317件のポスト</div></div>'
        "</div>"
        '<div class="x-aside-box"><div class="x-aside-title">おすすめユーザー</div>'
        '<div class="x-aside-user"><span class="x-ava sm">🌸</span>'
        '<span class="who"><span class="nm">ゆい</span><br>'
        '<span class="hd">@yui_chan</span></span>'
        '<span class="x-aside-followbtn">フォロー</span></div>'
        '<div class="x-aside-user"><span class="x-ava sm">💬</span>'
        '<span class="who"><span class="nm">みく</span><br>'
        '<span class="hd">@miku_chan</span></span>'
        '<span class="x-aside-followbtn">フォロー</span></div>'
        "</div>"
        '<div class="x-aside-foot">この画面は練習用の再現です<br>'
        "実際のXではありません</div>"
        "</div>"
    )


def _x_wrap_web(phone_html, compact=False):
    """スマホ枠をWeb版レイアウト（左ナビ＋中央列＋右サイドバー）で包む。

    狭い幅ではラッパーが display:contents になり、従来のスマホ版の
    見た目のままになる。広い幅でのみ3カラムになる（CSS側で切替）。

    compact=True（解説など狭いコンテナ内での再現用）の場合は、ビューポート
    幅によらず「アイコンのみの細いナビ列＋タイムライン列」の2列に固定する
    専用クラスを付ける（IG版 igw-compact と同じ理由）。
    """
    cls = "x-web x-web-compact" if compact else "x-web"
    return f'<div class="{cls}">' + _x_web_nav() + phone_html + _x_web_aside() + "</div>"


def x_home_screen(clock, inner, tabs=True, fab=True, badge_msg=False, badge_bell=None,
                  web=False, compact=False):
    """Xのホーム（タイムライン）画面風に、ポスト群をスマホ枠で表示する。"""
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + _x_top_home()
        + (_x_tabs() if tabs else "")
        + inner
        + (_x_fab() if fab else "")
        + _x_bottom_nav(badge_msg=badge_msg, badge_bell=badge_bell)
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_detail_screen(clock, title, sub, inner, web=False, compact=False):
    """Xの詳細画面（ポストのスレッド表示など）風にスマホ枠で表示する。"""
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + _x_detail_head(title, sub)
        + inner
        + _x_bottom_nav()
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_profile_screen(clock, web=False, compact=False):
    """鍵付きアカウントのプロフィール画面風にスマホ枠で表示する（場面1用）。"""
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + '<div class="x-detail-head"><span class="x-back">‹</span><div>'
        + '<div class="x-detail-title">そらの裏アカ ' + _X_SVG_LOCK + "</div>"
        + '<div class="x-detail-sub">3件のポスト</div></div></div>'
        + '<div class="x-cover"></div>'
        + '<div class="x-profile-body"><div class="x-profile-top">'
        + '<span class="x-ava big">🙂</span>'
        + '<span class="x-followbtn">プロフィールを編集</span></div>'
        + '<div class="x-profile-name">そらの裏アカ ' + _X_SVG_LOCK + "</div>"
        + '<div class="x-profile-handle">@sora_ura</div>'
        + '<div class="x-locknote"><span>🔒</span><span>'
        + '<span class="ttl">鍵付きアカウント</span><br>'
        + "ポストはフォロワーだけが見られます。フォロワー以外の人には、"
        + "ポストの内容は表示されません。</span></div>"
        + '<div class="x-counts"><span><b>8</b> フォロー中</span>'
        + '<span><b>12</b> フォロワー</span></div>'
        + "</div>"
        + '<div class="x-follower-list"><span class="ttl">フォロワー（12人）</span><br>'
        + "ゆい、みく、りく、さくら…ほか8人</div>"
        + _x_bottom_nav()
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_dm_screen(clock, name, username, avatar, messages, attachment=None,
                time_divider=None, web=False, compact=False):
    """XのDM画面風に、吹き出しでメッセージを表示する。messages は ("other"/"me", 本文)。"""
    rows = []
    if time_divider:
        rows.append(f'<div class="x-msg-time">{_html.escape(time_divider)}</div>')
    for who, text in messages:
        if who == "me":
            rows.append(
                f'<div class="x-msg-row"><div class="x-msg me">{_html.escape(text)}</div></div>'
            )
        else:
            rows.append(
                f'<div class="x-msg-row"><span class="x-ava sm">{avatar}</span>'
                f'<div class="x-msg">{_html.escape(text)}</div></div>'
            )
    if attachment:
        rows.append(attachment)
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + '<div class="x-detail-head"><span class="x-back">‹</span>'
        + f'<span class="x-ava sm">{avatar}</span><div>'
        + f'<div class="x-detail-title">{_html.escape(name)}</div>'
        + f'<div class="x-detail-sub">@{_html.escape(username)}</div></div></div>'
        + '<div class="x-dm-body">' + "".join(rows) + "</div>"
        + '<div class="x-dm-input"><span>メッセージを入力</span>'
        + '<span class="ig-input-icons">' + _X_SVG_IMAGE + "</span></div>"
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


def x_dm_list_screen(clock, rows_data, web=False, compact=False):
    """Xのメッセージ一覧風に、複数人からのメッセージを表示する。

    rows_data は (アバター絵文字, 名前, ユーザー名, プレビュー, 時刻, 未読フラグ)。
    """
    rows = []
    for avatar, name, username, preview, time, unread in rows_data:
        cls = "x-dm-list-row unread" if unread else "x-dm-list-row"
        dot = '<span class="x-unread-dot"></span>' if unread else ""
        rows.append(
            f'<div class="{cls}"><span class="x-ava">{avatar}</span><div>'
            '<div class="x-name-row">'
            f'<span class="x-name">{_html.escape(name)}</span>'
            f'<span class="x-handle">@{_html.escape(username)}</span></div>'
            f'<div class="prev">{_html.escape(preview)}</div></div>'
            f'<span class="tm">{time}</span>{dot}</div>'
        )
    html = (
        '<div class="x-phone">'
        + _x_status_bar(clock)
        + '<div class="x-detail-head"><span class="x-top-ava">🙂</span><div>'
        + '<div class="x-detail-title">メッセージ</div></div></div>'
        + "".join(rows)
        + _x_bottom_nav(badge_msg=True)
        + "</div>"
    )
    st.markdown(_x_wrap_web(html, compact) if web else html, unsafe_allow_html=True)


# ---------- v9: 鍵垢シナリオの選択肢をX風にする（表示のみ） ----------
_LOCKED_CHOICE_CONTEXTS = {
    "start": "post",      # 場面1：投稿前の操作
    "written": "reply",   # 場面2：自分のポストへの返信が来ている場面
    "night": "reply",     # 場面3：返信が来ている場面
    "nextday": "plain",   # 場面2（別ルート）：学校で直接会う場面
    "morning": "dm",      # 場面4：DMで知らされた場面
    "apology": "plain",   # 場面5：直接謝る場面
    "spread": "plain",    # 場面5：拡散していく場面
    "school": "plain",    # 場面6：先生・家の人の場面
}

_X_CHOICE_CSS_COMMON = _IG_CHOICE_CSS_COMMON
_X_CHOICE_CSS_BY_CONTEXT = {
    # 投稿作成の文脈：白地＋グレーの丸枠ボタン（ホバーでXブルー）
    "post": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #0f1419;'
        ' border: 1.5px solid #cfd9de; border-radius: 999px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #1d9bf0; color: #1d9bf0; background-color: #ffffff; }'
    ),
    "plain": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #0f1419;'
        ' border: 1.5px solid #cfd9de; border-radius: 999px; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #1d9bf0; color: #1d9bf0; background-color: #ffffff; }'
    ),
    # 返信の文脈：入力欄まわりの候補チップ風ボタン
    "reply": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #eff3f4; color: #0f1419;'
        ' border: 1.5px solid #eff3f4; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' background-color: #e8f5fe; border-color: #1d9bf0; color: #0f1419; }'
    ),
    # DMの文脈：メッセージ入力欄まわりの候補風ボタン
    "dm": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: #ffffff; color: #0f1419;'
        ' border: 1.5px solid #cfd9de; border-radius: 999px; padding-left: 1.3rem; }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #1d9bf0; color: #1d9bf0; background-color: #ffffff; }'
    ),
}


def _x_choice_style(context):
    """鍵垢シナリオ画面用に、背景と選択肢ボタンの見た目をX風にするCSSを差し込む。"""
    css = _X_CHOICE_CSS_COMMON + _X_CHOICE_CSS_BY_CONTEXT.get(
        context, _X_CHOICE_CSS_BY_CONTEXT["plain"])
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _x_simple_button_style():
    """結末・「その後」画面の次へ進むボタンを、スマホ枠と同じ幅のX風ボタンにする。"""
    _x_choice_style("post")


def _x_choice_bar(context):
    """選択肢ボタンの上に、場面の文脈に合わせた入力欄風バーを表示する（装飾）。"""
    if context == "post":
        st.markdown(
            '<div class="x-composebar"><span class="x-top-ava">🙂</span>'
            '<span class="ph">いまどうしてる？</span>'
            '<span class="x-postbtn">ポストする</span></div>',
            unsafe_allow_html=True,
        )
    elif context == "reply":
        st.markdown(
            '<div class="x-choicebar"><span>ポストへの返信を入力</span>'
            '<span class="ig-input-icons">' + _X_SVG_IMAGE + "</span></div>",
            unsafe_allow_html=True,
        )
    elif context == "dm":
        st.markdown(
            '<div class="x-choicebar"><span>メッセージを入力</span>'
            '<span class="ig-input-icons">' + _X_SVG_IMAGE + "</span></div>",
            unsafe_allow_html=True,
        )


# ---------- シナリオ2（鍵垢）：SNS投稿＋流出・炎上 ----------
LOCKED_CLOCKS = {
    "start": "22:14",
    "written": "22:16",
    "night": "23:02",
    "nextday": "翌日 08:05",
    "morning": "翌日 07:48",
    "apology": "翌日 12:15",
    "spread": "翌日 17:05",
    "school": "翌々日 09:10",
}


def render_locked_play(node_id, node):
    clock = LOCKED_CLOCKS.get(node_id, "22:14")
    story_box(node["text"])
    st.write("")
    if node_id == "start":
        # 場面1：鍵付きアカウントのプロフィールを、Xのプロフィール画面風に表示する
        x_profile_screen(clock, web=True)
        notify_bar("💬 みくからDMが届いています（未読 1件）")
    elif node_id == "written":
        # 場面2：自分のポストと、フォロワーからの返信をスレッド表示する
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="3", reposts="0", likes="3", locked=True, big=True,
            detail_time="22:14 · フォロワーのみ",
        )
        inner += _x_post_html("🌸", "ゆい", "yui_chan", "22:16",
                              "それはひどいね…大丈夫？")
        inner += _x_post_html("💬", "みく", "miku_chan", "22:18",
                              "何があったか、今度聞くね")
        inner += _x_post_html("⚽", "りく", "riku_55", "22:21",
                              "えっ、何があったの？大丈夫？")
        x_detail_screen(clock, "ポスト", None, inner, web=True)
    elif node_id == "night":
        # 場面3：その夜。フォロワーから他愛のない返信が来ている
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="4", reposts="0", likes="3", locked=True, big=True,
            detail_time="22:14 · フォロワーのみ",
        )
        inner += _x_post_html("🌷", "さくら", "sakura_saku", "22:58",
                              "ねえ、明日の持ち物って体操服だっけ？")
        x_detail_screen(clock, "ポスト", None, inner, web=True)
    elif node_id == "nextday":
        # 場面2（別ルート）：学校で直接会って話す場面（SNS画面は出さない）
        chat_bubble("assistant", "友だち", "🙂", "08:05",
                    "昨日は言いすぎた。ごめん")
    elif node_id == "morning":
        # 場面4：翌朝。みくからのDMで、スクショの流出を知る
        inner = _x_post_html(
            "🙂", "そらの裏アカ", "sora_ura", "22:14",
            "あいつ、ほんとにむかつく。もう知らない…💢",
            replies="4", reposts="0", likes="3", locked=True,
        )
        x_home_screen(clock, inner, tabs=False, fab=False, web=True)
        notify_bar("朝、みくからメッセージが届きました（💬 DM 未読 1件）")
        x_dm_screen(
            clock, "みく", "miku_chan", "💬",
            [("other", "ねえ…これ、あなたの投稿じゃない？スクショが、他のクラスの子の"
              "ところにも回ってるみたい💦")],
            attachment=_x_shot_html(
                "（あなたの鍵アカ投稿のスクショ。鍵マークのついた画面が、"
                "そのまま写っています）"),
            time_divider="今日 07:48",
            web=True,
        )
    elif node_id == "apology":
        # 場面5：直接謝りに行く場面＋みくからのDM
        chat_bubble("assistant", "書かれた友だち", "🙂", "12:15",
                    "…直接言いに来てくれたのは、うれしい。でも、正直まだモヤモヤする。"
                    "しばらくは、ちょっと距離を置きたいな")
        x_dm_screen(
            clock, "みく", "miku_chan", "💬",
            [("other", "先生が間に入ってくれるって。あと、学校から家の人にも"
              "連絡が行くみたい…")],
            time_divider="今日 12:40",
            web=True,
        )
    elif node_id == "spread":
        # 場面5：スクショがまとめアカウントに載り、拡散していく場面
        inner = _x_post_html(
            "📷", "まとめアカウント", "matome_ch", "16:58",
            "【話題】鍵アカの愚痴スクショ、出回ってるらしい",
            replies="9", reposts="9", likes="12", views="1.2万",
            rt_on=True, attach=_x_shot_html(),
        )
        inner += _x_post_html("👤", "フォロワーの1人", "follower_san", "17:12",
                              "これ面白いね、他のグループにも送っちゃった（笑）")
        inner += _x_post_html("👤", "クラスの子", "classmate_6", "17:22",
                              "これ、うちの学校の話じゃない…？")
        x_home_screen(clock, inner, badge_bell="3", web=True)
        notify_bar("リポストが増えています（🔁 9 → 27）")
        notify_bar("書かれた友だちから、メッセージが届きました")
        x_dm_list_screen(clock, [
            ("🌸", "ゆい", "yui_chan",
             "ねえ、大丈夫…？スクショ、回ってきちゃった。心配で…", "17:05", False),
            ("💬", "みく", "miku_chan",
             "送った人に「消して」って言ったけど、もう何人にも回ってるって…", "17:20", False),
            ("🙂", "書かれた友だち", "tomodachi",
             "ねえ…あの投稿、私のことだよね。鍵アカでも、見えちゃうんだね…", "17:26", True),
        ], web=True)
    elif node_id == "school":
        # 場面6：先生に呼ばれる場面＋家の人からのメッセージ
        chat_bubble("assistant", "先生", "🧑‍🏫", "09:10",
                    "話を聞かせてください。書いた理由も、広がってしまったことも、"
                    "いっしょに整理しましょう")
        notify_bar("学校から、家の人に連絡が行きました")
        x_dm_screen(
            clock, "家の人", "kazoku", "🏠",
            [("other", "学校から聞いたよ。今日はゆっくり話そう")],
            time_divider="今日 18:30",
            web=True,
        )
    # 選択肢ボタン（この後にメイン側で描画される）を、場面の文脈に合わせた
    # X風の見た目にする（ボタン自体とラベルは従来のまま）
    _context = _LOCKED_CHOICE_CONTEXTS.get(node_id, "plain")
    _x_choice_style(_context)
    _x_choice_bar(_context)


def render_locked_ending():
    _x_simple_button_style()
    inner = _x_post_html(
        "📷", "まとめアカウント", "matome_ch", "08:12",
        "【拡散希望】鍵アカで友だちの悪口を書いてた子がいるらしい…",
        replies="47", reposts="58", likes="34", views="5.6万",
        rt_on=True, attach=_x_shot_html(),
    )
    x_home_screen("08:12", inner, tabs=False)
    if ss.ending_node == "end_trap":
        notify_bar("コメントが次々に増えています（💬 3件 → 12件 → 47件 → 96件）")
        inner = _x_post_html("👤", "だれか1", "dareka_1", "08:15",
                             "え、ひどくない？")
        inner += _x_post_html("👤", "だれか2", "dareka_2", "08:19",
                              "鍵アカなら何書いてもいいと思ったの？")
        inner += _x_post_html("👤", "だれか3", "dareka_3", "08:26",
                              "書かれた人の気持ち、考えたことある？")
        inner += _x_post_html("👤", "だれか4", "dareka_4", "08:31",
                              "同じ学校の子らしいよ…")
        inner += _x_post_html(
            "📷", "まとめアカウント", "matome_ch", "09:02",
            "（続報）コメント欄、まだ増えています",
            replies="96", reposts="210", likes="128", views="9.8万",
            rt_on=True)
        x_home_screen("09:02", inner, tabs=False)
    else:  # end_trap_light
        notify_bar("コメントが増えています（💬 3件 → 8件）")
        inner = _x_post_html("👤", "だれか", "dareka_1", "08:15",
                             "消したみたいだけど、スクショは残るよね…")
        x_home_screen("08:15", inner, tabs=False)


# ---------- シナリオ3（ゲーム）：チャットUI ----------
GAME_INTRO = [
    ("other", "やっほー！今日も一緒に遊ぼう！", "16:02"),
    ("me", "いいよ！今日も勝とうね", "16:02"),
    ("other", "ねえねえ、もっと仲良くなりたいな！", "16:03"),
]


import html as _html

# ゲーム内の出来事としてのシステムメッセージ（場面の合間に流れる演出専用）
GAME_SYS_AFTER = {
    "talk1": "⚔ ボス戦に勝利しました！　経験値をゲット",
    "talk2": "🎁 ログインボーナスを受け取りました",
    "talk3": "🎁 アイテム『ほのおの弓』を手に入れた！",
    "talk4": "📅 週末イベントのお知らせが届きました",
    "q3": "🏆 週末大会のエントリー受付が始まりました",
}
# タロウがスタンプを送ってくる場面（演出専用）
GAME_STAMP_AFTER = {"talk2": "👍", "talk3": "🔥"}
# パーティのもう1人「ユウキ⚔」の雑談（演出専用：質問を会話の流れに紛れさせる）
GAME_PARTY_AFTER = {
    "talk1": [("ユウキ⚔", "16:06", "ナイス〜！ぼくの回復、間に合ってよかった")],
    "talk3": [("ユウキ⚔", "16:17", "大剣かっこいいよね。ぼくは杖派だな〜")],
    "q2": [("ユウキ⚔", "16:21", "つぎのエリア、どんなところだろ。楽しみ！")],
    "talk4": [("ユウキ⚔", "16:26", "大会、ぼくも出たいなあ。練習しよ")],
}


def _gl_other(name, time, text, new=False):
    cls = "gl-line gl-new" if new else "gl-line"
    return (f'<div class="{cls}"><span class="gl-time">[{time}]</span> '
            f'<span class="gl-name-other">{_html.escape(name)}</span>'
            f'：{_html.escape(text)}</div>')


def _gl_me(time, text):
    return (f'<div class="gl-line"><span class="gl-time">[{time}]</span> '
            f'<span class="gl-name-me">あなた</span>：{_html.escape(text)}</div>')


def _gl_sys(text):
    return f'<div class="gl-sys">―― {_html.escape(text)} ――</div>'


def _gl_stamp(name, stamp):
    return (f'<div class="gl-line"><span class="gl-name-other">{_html.escape(name)}</span>'
            f' がスタンプを送信しました</div><div class="gl-stamp">{stamp}</div>')


def _fn_other(name, time, text, new=False):
    """フォートナイト風チャット：相手（タロウ／ユウキ）の吹き出し。"""
    name_cls = "fn-name-yuki" if "ユウキ" in name else "fn-name-taro"
    cls = "fn-msg other new" if new else "fn-msg other"
    return (f'<div class="{cls}"><div class="fn-bub">'
            f'<div class="fn-mhead"><span class="{name_cls}">{_html.escape(name)}</span>'
            f'<span class="fn-mtime">{time}</span></div>'
            f'{_html.escape(text)}</div></div>')


def _fn_me(time, text):
    """フォートナイト風チャット：自分の吹き出し（右寄せ・水色）。"""
    return (f'<div class="fn-msg me"><div class="fn-bub">'
            f'<div class="fn-mhead"><span class="fn-name-me">あなた</span>'
            f'<span class="fn-mtime">{time}</span></div>'
            f'{_html.escape(text)}</div></div>')


def _fn_sys(text):
    return f'<div class="fn-sys">―― {_html.escape(text)} ――</div>'


def _fn_stamp(name, stamp):
    return (f'<div class="fn-typing">{_html.escape(name)} がスタンプを送信しました</div>'
            f'<div class="fn-stamp">{stamp}</div>')


def _fn_topbar():
    return ('<div class="fn-topbar"><div class="fn-player">'
            '<span class="fn-ava">🦊</span><span>そら</span>'
            '<span class="fn-lv">Lv.12</span></div>'
            '<div class="fn-chips"><span class="fn-chip">🪙 1,240</span>'
            '<span class="fn-chip">⭐ 350</span><span class="fn-chip">⚙️</span></div></div>')


def _fn_party(status):
    members = [("🦊", "そら", True), ("🎮", "タロウ", False), ("⚔", "ユウキ", False)]
    cards = []
    for ava, name, is_me in members:
        cls = "fn-member me" if is_me else "fn-member"
        label = f"{name}（あなた）" if is_me else name
        cards.append(
            f'<div class="{cls}"><div class="fn-mname">{ava} {label}</div>'
            f'<div class="fn-mstat">{status}</div></div>'
        )
    return '<div class="fn-party">' + "".join(cards) + "</div>"


# マッチ中の「残り人数」風の装飾（場面が進むほど減っていく・演出専用）
FN_REMAINING = {"talk1": 42, "talk2": 35, "q1": 31, "talk3": 28,
                "q2": 24, "talk4": 19, "q3": 15, "q4": 11}


def _fn_frame(mode, log_html, node_id=None):
    """フォートナイト風ゲーム画面の枠。

    mode: "lobby"（ロビー：パーティ一覧＋プレイボタン装飾）
          "match"（マッチ中：ステータスチップ＋チャット）
          "end"  （結末：ロビーに戻った表示＋チャット）
          "after"（その後：チャットのみ）
    """
    parts = ['<div class="fn-frame">', _fn_topbar()]
    if mode == "lobby":
        parts.append(_fn_party("🟢 準備OK"))
        parts.append('<div class="fn-playrow"><span class="fn-playbtn">▶ プレイ</span></div>')
    elif mode == "match":
        remaining = FN_REMAINING.get(node_id, 24)
        parts.append(
            '<div class="fn-modebar"><span class="fn-mode">⚔ マッチ中</span>'
            f'<span class="fn-chip">残り {remaining}人</span>'
            '<span class="fn-chip">⏱ ストーム接近中</span></div>'
        )
        parts.append(_fn_party("🎮 プレイ中"))
    elif mode == "end":
        parts.append(
            '<div class="fn-modebar"><span class="fn-mode lobby">🏠 ロビー</span>'
            '<span class="fn-chip">マッチが終了しました</span></div>'
        )
    parts.append(
        '<div class="fn-chat"><div class="fn-chat-title">💬 パーティーチャット</div>'
        + log_html + "</div>"
    )
    if mode in ("lobby", "match"):
        parts.append(
            '<div class="fn-input"><span>チャットを入力…</span>'
            '<span class="fn-send">送信</span></div>'
        )
    parts.append("</div>")
    return "".join(parts)


def _fn_log_lines(include_current):
    """パーティーチャットの発言列（HTML）を組み立てる。会話内容・順序は従来どおり。"""
    nodes = SCENARIOS["game"]["nodes"]
    by_stage = {}
    for nid, n in nodes.items():
        if n.get("stage"):
            by_stage[n["stage"]] = (nid, n)
    lines = []
    lines.append(_fn_sys("ゲームトークに接続しました"))
    lines.append(_fn_sys("タロウ がパーティに参加しました"))
    lines.append(_fn_sys("ユウキ⚔ がパーティに参加しました"))
    for who, text, t in GAME_INTRO:
        if who == "other":
            lines.append(_fn_other("タロウ🎮", t, text))
        else:
            lines.append(_fn_me(t, text))
    lines.append(_fn_stamp("タロウ🎮", "🎉"))
    lines.append(_fn_other("ユウキ⚔", "16:03", "よろしくね〜！今日は3人で勝とう！"))
    for stage, label in ss.history:
        if stage == nodes["start"]["stage"]:
            continue
        nid, n = by_stage[stage]
        lines.append(_fn_other("タロウ🎮", n["time"], n["ask"]))
        reply = next((c.get("reply", label) for c in n["choices"]
                      if c["label"] == label), label)
        lines.append(_fn_me(n["time"], reply))
        if nid in GAME_SYS_AFTER:
            lines.append(_fn_sys(GAME_SYS_AFTER[nid]))
        if nid in GAME_STAMP_AFTER:
            lines.append(_fn_stamp("タロウ🎮", GAME_STAMP_AFTER[nid]))
        for pname, ptime, ptext in GAME_PARTY_AFTER.get(nid, []):
            lines.append(_fn_other(pname, ptime, ptext))
    if include_current:
        cur = nodes[ss.node]
        if cur.get("ask"):
            lines.append('<div class="fn-typing">タロウ が入力中…</div>')
            lines.append(_fn_other("タロウ🎮", cur["time"], cur["ask"], new=True))
    return lines


def game_bubbles(include_current):
    """フォートナイト風：ロビー／マッチ画面＋パーティーチャットで会話を再現する（v10）。"""
    log_html = "".join(_fn_log_lines(include_current))
    mode = "lobby" if ss.node == "start" else "match"
    st.markdown(_fn_frame(mode, log_html, ss.node), unsafe_allow_html=True)


def render_game_ending():
    """結末画面（ゲーム）：チャットの締め＋現実への切り替わりを示してから本文へ渡す。"""
    _fn_simple_button_style()
    lines = _fn_log_lines(include_current=False)
    lines.append(_fn_sys("マッチが終了しました"))
    lines.append(_fn_sys("ログアウトしました"))
    st.markdown(_fn_frame("end", "".join(lines)), unsafe_allow_html=True)
    st.markdown(
        '<div class="fn-transition">📵 ゲームの画面は、ここまでです'
        '<span class="fn-tr-sub">―― このあと起きたことは、ゲームの中ではなく、'
        '現実の場面です ――</span></div>',
        unsafe_allow_html=True,
    )


def render_game_play(node):
    if ss.node == "start":
        story_box(node["text"])
        st.write("")
        game_bubbles(include_current=False)
        _fn_choice_style("play")
    else:
        game_bubbles(include_current=True)
        st.caption("どう返事する？　下のボタンから選んでね")
        _fn_choice_style("chat")
        _fn_choice_bar()


# ---------- v10: ゲームシナリオの選択肢をフォートナイト風にする（表示のみ） ----------
# 選択肢ボタン自体は従来のStreamlitボタンのまま（ラベル＝ログ記録に使うため不変）。
# ここでは「背景＋ボタン見た目」のCSSと、チャット入力欄風バーの装飾だけを差し込む。
_FN_CHOICE_CSS_COMMON = (
    '[data-testid="stAppViewContainer"] { background-color: rgba(25, 18, 51, 0.05); }'
    '[data-testid="stAppViewContainer"] .stButton > button {'
    ' white-space: normal; height: auto; text-align: left; line-height: 1.5; }'
)
_FN_CHOICE_CSS_BY_CONTEXT = {
    # 導入場面：ロビーの「プレイ」ボタンのような大きな黄色ボタン
    "play": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background: linear-gradient(180deg, #ffe93c, #ffc61a); color: #23233a;'
        ' border: none; border-radius: 6px; font-size: 1.3rem; font-weight: 900;'
        ' font-style: italic; letter-spacing: 0.08em; text-align: center;'
        ' padding: 0.85rem 1.2rem;'
        ' clip-path: polygon(1.2% 0, 100% 0, 98.8% 100%, 0 100%); }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' background: linear-gradient(180deg, #fff06a, #ffd21f); color: #23233a; }'
    ),
    # チャット場面：入力欄まわりのクイック返信チップ風ボタン（角ばった濃紺＋水色枠）
    "chat": (
        '[data-testid="stAppViewContainer"] .stButton > button {'
        ' background-color: rgba(13, 10, 34, 0.94); color: #eaf6ff;'
        ' border: 2px solid #37c8f5; border-radius: 6px;'
        ' font-size: 1.12rem; font-weight: 700; padding: 0.6rem 1.1rem;'
        ' clip-path: polygon(0 0, 100% 0, 100% calc(100% - 10px),'
        ' calc(100% - 10px) 100%, 0 100%); }'
        '[data-testid="stAppViewContainer"] .stButton > button:hover {'
        ' border-color: #ffe93c; color: #ffffff; background-color: #1b1440; }'
    ),
}


def _fn_choice_style(context):
    """ゲームシナリオ画面用に、背景と選択肢ボタンの見た目をフォートナイト風にするCSSを差し込む。"""
    css = _FN_CHOICE_CSS_COMMON + _FN_CHOICE_CSS_BY_CONTEXT.get(
        context, _FN_CHOICE_CSS_BY_CONTEXT["chat"])
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _fn_simple_button_style():
    """結末・「その後」画面の次へ進むボタンを、ゲーム画面風ボタンにする。"""
    _fn_choice_style("chat")


def _fn_choice_bar():
    """選択肢ボタンの上に、チャット入力欄風バーを表示する（装飾）。"""
    st.markdown(
        '<div class="fn-choicebar"><span>💬 タロウへの返事を入力…</span>'
        '<span class="fn-send">送信</span></div>',
        unsafe_allow_html=True,
    )


# ============================================================
# v6：失敗の「その後」場面（結末の後・解説の前に見せる演出専用）
# ・「次へ」で進む直線的な場面列。選択肢は追加しない
# ・ログ記録・結末カテゴリ・解説のタイムラインには一切影響しない
# ============================================================
def _after_head(when):
    st.markdown(f'<div class="after-head">🕐 {when}</div>', unsafe_allow_html=True)


def _game_after_frame(lines):
    """「その後」用のフォートナイト風フレーム（ロビー枠＋チャットのみ）。"""
    log_html = "".join(lines)
    st.markdown(_fn_frame("after", log_html), unsafe_allow_html=True)


# ---------- v8: シナリオ1（写真）「その後」用のInstagram風画面 ----------
def ig_dm_thread_screen(clock, title, sub, head_avatar, messages, time_divider=None):
    """「その後」用：InstagramのDMスレッド画面。

    messages は (アバター絵文字, 送信者名またはNone, 本文, 時刻) のリスト。
    送信者名がある場合（グループ）は、吹き出しの上に名前を小さく表示する。
    末尾には既読表示を付ける。
    """
    rows = []
    if time_divider:
        rows.append(f'<div class="ig-time-divider">{_html.escape(time_divider)}</div>')
    for avatar, name, text, time in messages:
        if name:
            rows.append(f'<div class="ig-dm-sender">{_html.escape(name)}</div>')
        rows.append(
            f'<div class="ig-msg-row"><span class="ig-ava">{avatar}</span>'
            f'<div class="ig-msg">{_html.escape(text)}</div>'
            f'<span class="ig-msg-time">{time}</span></div>'
        )
    rows.append('<div class="ig-read">既読</div>')
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-dm-head"><span class="ig-back">‹</span>'
        + f'<div class="ig-avatar sm plain"><span>{head_avatar}</span></div>'
        + f'<div><div class="ig-username">{_html.escape(title)}</div>'
        + f'<div class="ig-sub">{_html.escape(sub)}</div></div>'
        + '<span class="ig-dm-head-icons">' + _IG_SVG_PHONE + _IG_SVG_VIDEO + '</span></div>'
        + '<div class="ig-dm-body">' + "".join(rows) + "</div>"
        + '<div class="ig-dm-input"><span>メッセージ…</span>'
        + '<span class="ig-input-icons">' + _IG_SVG_MIC + _IG_SVG_IMAGE + _IG_SVG_SMILE + '</span></div>'
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def ig_repost_screen(clock):
    """「その後」用：知らないアカウントが、消したはずの写真を転載している投稿画面。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-topbar"><span class="ig-logo">Instagram</span>'
        + '<span class="ig-top-icons">' + _IG_SVG_PLUS + _IG_SVG_HEART
        + _IG_SVG_SEND + '</span></div>'
        + '<div class="ig-profile"><div class="ig-avatar plain"><span>👤</span></div>'
        + '<div><div class="ig-username">だれかのアカウント</div>'
        + '<div class="ig-sub">公開アカウント</div></div>'
        + '<div class="ig-dots">•••</div></div>'
        + '<div class="ig-photo">' + _ig_station_photo_html() + "</div>"
        + '<div class="ig-actions">' + _IG_SVG_HEART + _IG_SVG_COMMENT + _IG_SVG_SEND
        + '<span class="ig-spacer"></span>' + _IG_SVG_BOOKMARK + "</div>"
        + '<div class="ig-likes">いいね！18件</div>'
        + '<div class="ig-caption"><b>だれかのアカウント</b> '
        + '（あなたが消したはずの写真が、そのまま載っています）</div>'
        + '<div class="ig-caption" style="color:#8a8a8a">コメント6件を見る</div>'
        + '<div class="ig-posttime">19:47</div>'
        + _ig_bottom_nav()
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def ig_follow_request_screen(clock):
    """「その後」用：知らないアカウントからのフォローリクエスト画面（承認／削除は装飾）。"""
    html = (
        '<div class="ig-phone">'
        + _ig_status_bar(clock)
        + '<div class="ig-back-head"><span class="ig-back">‹</span>'
        + '<span>フォローリクエスト</span></div>'
        + '<div class="ig-follow-row"><span class="ig-ava big">👤</span>'
        + '<div><div class="ig-username">知らないアカウント</div>'
        + '<div class="ig-sub">あなたをフォローしたいようです</div></div>'
        + '<span class="ig-follow-btns"><span class="ig-btn-approve">承認</span>'
        + '<span class="ig-btn-delete">削除</span></span></div>'
        + "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


# ---------- シナリオ1（写真）：罠エンドの「その後」 ----------
def _photo_trap_after_0():  # その日の夜
    _ig_simple_button_style()
    story_box(
        "家に帰って、家の人に全部話しました。\n\n"
        "投稿は消しました。アカウントも、消すことにしました。\n\n"
        "…でも、その前に、こんなものが届いていました。"
    )
    notify_bar("知らないアカウントが、あなたの写真を投稿しています")
    ig_repost_screen("20:12")
    story_box("消したはずの写真は、もう誰かの手に渡っていました。")


def _photo_trap_after_1():  # 次の日（学校）
    story_box(
        "次の日、学校。昼休みになると、友だちが心配そうに声をかけてきました。"
    )
    ig_dm_thread_screen(
        "12:26", "ゆい・りく", "グループ ・ 3人", "🌸",
        [
            ("🌸", "ゆい",
             "ねえ、あの写真…他のクラスの子も見てたよ。"
             "「わくわくランドの近くの子」って言われてた", "12:20"),
            ("⚽", "りく",
             "知らない人が、帰りのバス停で待ってたら会えるかも、とか言ってたらしい。"
             "気をつけてね", "12:24"),
        ],
        time_divider="今日",
    )
    story_box("自分ではもう消した写真のことが、学校の中でも知られていました。")


def _photo_trap_after_2():  # 数日後（帰り道）
    story_box(
        "数日後。学校の帰り道。\n\n"
        "後ろを歩く人の足音が、ずっと同じ距離でついてくる気がしました。\n\n"
        "振り返ると、知らない人が、スマホを見ながら歩いていました。\n\n"
        "気のせいかもしれません。でも、家に着くまで、心臓がドキドキしていました。"
    )
    ig_dm_thread_screen(
        "16:58", "家の人", "家族", "🏠",
        [("🏠", None,
          "しばらくは、帰りは迎えに行くね。何かあったら、すぐ電話して", "16:58")],
        time_divider="今日",
    )


def _photo_trap_after_3():  # 1週間後
    story_box(
        "1週間たちました。\n\n"
        "あの写真は今も、知らないアカウントに残ったままです。"
        "「消してください」と伝えても、返事はありません。\n\n"
        "新しいアカウントを作っても、「あの写真の子」と見られる感じは、消えませんでした。"
    )
    ig_dm_thread_screen(
        "18:10", "ゆい", "yui_chan", "🌸",
        [("🌸", None,
          "ごめんね…わたしが撮った写真で、こんなことになって", "18:10")],
        time_divider="今日",
    )


# ---------- シナリオ1（写真）：間一髪エンドの「その後」（短縮版） ----------
def _photo_caution_after_0():  # その日の夜
    _ig_simple_button_style()
    story_box(
        "ブロックして、家の人に相談しました。\n\n"
        "…でも、その夜。別の知らないアカウントから、フォローリクエストが届きました。"
    )
    notify_bar("知らないアカウントから、フォローリクエストが届いています")
    ig_follow_request_screen("20:05")
    story_box(
        "「わくわくランドの近くの子」ということまでは、もうバレてしまっています。\n\n"
        "家の人と相談して、知らない人からのリクエストは、全部断ることにしました。"
    )


def _photo_caution_after_1():  # 数日後
    story_box(
        "数日たちました。\n\n"
        "バスに乗るたびに、少しドキッとしてしまいます。\n\n"
        "あれから、投稿を見られる範囲は「友だちだけ」に変えました。\n\n"
        "大事にはなりませんでした。でも、「あと少しで、もっと知られていたかも」"
        "という気持ちは残りました。"
    )


# ---------- シナリオ2（鍵垢）：罠エンド（拡散ルート）の「その後」 ----------
def _locked_trap_after_0():  # 数日後（教室）
    _x_simple_button_style()
    story_box(
        "数日後。学校に行くと、教室の空気がいつもと違いました。\n\n"
        "楽しそうに話していた友だちが、あなたが近づくと、ぱっと話をやめました。"
    )
    x_dm_screen(
        "12:18", "ゆい", "yui_chan", "🌸",
        [("other", "ねえ…あの投稿のこと、まだ他のクラスの子が話してたよ。"
          "もう消えた話だと思ってたのに…")],
        time_divider="今日",
    )


def _locked_trap_after_1():  # 1週間後（書かれた本人との関係）
    story_box(
        "1週間たちました。\n\n"
        "書かれた友だちとは、目が合っても、話しかけられなくなりました。\n\n"
        "昼休み。友だちは、別のグループの子たちとごはんを食べるようになりました。\n\n"
        "前は毎日、いっしょに笑っていたのに…。"
    )


def _locked_trap_after_2():  # 2週間後（スクショの再浮上）
    notify_bar("別のグループのチャットに、あのスクショが出てきました")
    x_dm_screen(
        "17:40", "みく", "miku_chan", "💬",
        [("other", "ねえ…他のグループで、あのスクショの話が出てるって。"
          "「これ、前に回ってたやつだ」って言われてるみたい")],
        time_divider="今日",
    )
    story_box(
        "もう消えたと思っていたのに、また出てきました。\n\n"
        "一度出てしまったスクショは、誰のスマホの中で眠っているか、分かりません。"
    )


def _locked_trap_after_3():  # 1か月後
    inner = _x_post_html(
        "📷", "まとめアカウント", "matome_ch", "1か月後",
        "【話題】鍵アカの愚痴スクショ、出回ってるらしい",
        replies="96", reposts="210", likes="128", views="9.8万",
        rt_on=True, attach=_x_shot_html(),
    )
    x_home_screen("12:00", inner, tabs=False)
    story_box(
        "1か月たっても、まとめアカウントの投稿は残ったままです。\n\n"
        "検索すると、今でも出てきます。\n\n"
        "書いたのは一瞬でした。でも、消える日は来ませんでした。"
    )


# ---------- シナリオ2（鍵垢）：罠エンド（謝罪ルート）の「その後」 ----------
def _locked_light_after_0():  # 数日後
    _x_simple_button_style()
    story_box(
        "数日たちました。\n\n"
        "友だちは「もういいよ」と言ってくれたけれど、"
        "前みたいに笑って話せる感じではありません。\n\n"
        "昼休み、友だちは別のグループの子たちと過ごすようになりました。"
    )


def _locked_light_after_1():  # 1週間後
    x_dm_screen(
        "17:32", "ゆい", "yui_chan", "🌸",
        [("other", "ねえ…他のグループで、あのスクショの話をしてる子がいたって。"
          "すぐ消えたみたいだけど、まだ持ってる人がいるのかも")],
        time_divider="今日",
    )
    story_box(
        "広がりは止まったはずでした。\n\n"
        "でも、スクショのコピーまでは、止められていませんでした。"
    )


def _locked_light_after_2():  # 2週間後
    story_box(
        "2週間たちました。\n\n"
        "友だちとは、少しずつ話せるようになってきました。\n\n"
        "でも、「誰かのスマホに、あのスクショが残っているかもしれない」"
        "という気持ちは、今も消えません。"
    )


# ---------- シナリオ3（ゲーム）：罠エンドの「その後」 ----------
def _game_trap_after_0():  # その日の夜
    _fn_simple_button_style()
    _game_after_frame([
        _fn_sys("タロウ からダイレクトメッセージが届きました"),
        _fn_other("タロウ🎮", "19:42", "なんで逃げるの？ぼくは、ただ会いたかっただけだよ"),
        _fn_other("タロウ🎮", "19:43", "明日も、あの川沿いの道を通るんでしょ？"),
    ])
    story_box(
        "その日の夜。家に帰って、家の人に全部話しました。\n\n"
        "タロウは、あなたがいつ・どの道を通るかまで、知ってしまっています。\n\n"
        "タロウはブロックして、ゲームもしばらくやめることにしました。"
    )


def _game_trap_after_1():  # 次の日
    _fn_simple_button_style()
    story_box(
        "次の日。学校に行くとき、川沿いの道を避けて、遠回りするようになりました。\n\n"
        "クラスの友だちがゲームの話をしていると、それだけでドキッとしてしまいます。"
    )
    chat_bubble("assistant", "家の人", "🏠", "07:35",
                "しばらくは、帰りは迎えに行くね。何かあったら、すぐ電話して")


def _game_trap_after_2():  # 数日後（ログイン画面）
    _fn_simple_button_style()
    _game_after_frame([
        _fn_sys("ゲームトークに接続しました"),
        _fn_sys("タロウ はブロック中です"),
    ])
    story_box(
        "数日後。ゲームのログイン画面を開きました。\n\n"
        "フレンド一覧には、ブロックしたタロウの名前が残っています。\n\n"
        "タロウのアカウントは、運営の会社に伝えて、使えなくしてもらいました。\n\n"
        "…でも、タロウが知ってしまった情報は、消えません。"
    )


def _game_trap_after_3():  # 1週間後
    _fn_simple_button_style()
    story_box(
        "1週間たちました。\n\n"
        "新しいアカウントを作って、ゲームは再開しました。\n\n"
        "でも、誰かに学校や町のことを聞かれると、答える前に指が止まるようになりました。\n\n"
        "ゲームは、前みたいに楽しめなくなっていました。"
    )


# ---------- シナリオ3（ゲーム）：間一髪エンドの「その後」（短縮版） ----------
def _game_caution_after_0():  # 数日後
    _fn_simple_button_style()
    _game_after_frame([
        _fn_other("タロウ🎮", "16:15", "ねえ、あと1つだけ教えてよ。ね？"),
        _fn_other("タロウ🎮", "16:16", "だめ？そっか…"),
    ])
    story_box(
        "数日たちました。\n\n"
        "タロウは、あれからも、たまに「あと1つだけ」と聞いてきます。\n\n"
        "あの時、もう1つ答えていたら…と思うと、少し怖くなります。\n\n"
        "家の人に話して、タロウとは遊ぶのをやめることにしました。"
    )


AFTERMATH_SCENES = {
    ("photo", "end_trap"): [
        ("その日の夜", _photo_trap_after_0),
        ("次の日（学校）", _photo_trap_after_1),
        ("数日後（帰り道）", _photo_trap_after_2),
        ("1週間後", _photo_trap_after_3),
    ],
    ("photo", "end_caution"): [
        ("その日の夜", _photo_caution_after_0),
        ("数日後", _photo_caution_after_1),
    ],
    ("locked", "end_trap"): [
        ("数日後（教室）", _locked_trap_after_0),
        ("1週間後", _locked_trap_after_1),
        ("2週間後", _locked_trap_after_2),
        ("1か月後", _locked_trap_after_3),
    ],
    ("locked", "end_trap_light"): [
        ("数日後", _locked_light_after_0),
        ("1週間後", _locked_light_after_1),
        ("2週間後", _locked_light_after_2),
    ],
    ("game", "trap"): [
        ("その日の夜", _game_trap_after_0),
        ("次の日", _game_trap_after_1),
        ("数日後", _game_trap_after_2),
        ("1週間後", _game_trap_after_3),
    ],
    ("game", "caution"): [
        ("数日後", _game_caution_after_0),
    ],
}


def get_aftermath_scenes():
    """現在の結末に対応する「その後」場面の一覧を返す（なければ空リスト）。"""
    if ss.scenario == "game":
        key = ("game", ss.outcome)
    else:
        key = (ss.scenario, ss.ending_node)
    return AFTERMATH_SCENES.get(key, [])


# ---------- v12: プレイ画面の全画面化（プレイ中だけ差し込むCSS） ----------
# プレイ中は「スマホ枠の中の小さな画面」ではなく、ブラウザの表示領域
# いっぱいに広げて、本物のアプリを全画面で触っている感覚にする。
# このCSSはプレイ画面の描画時にだけ差し込むので、ID入力・シナリオ選択・
# 結末・「その後」・解説・先生用集計のレイアウトには影響しない。
# セレクタはメイン領域（stMain）配下に限定し、サイドバーには効かせない。
_PLAY_FULLSCREEN_CSS_COMMON = (
    # Streamlit標準のヘッダー／デコレーションを隠す
    'header[data-testid="stHeader"] { display: none !important; }'
    '[data-testid="stDecoration"] { display: none !important; }'
    '[data-testid="stStatusWidget"] { display: none !important; }'
    '[data-testid="stAppDeployButton"] { display: none !important; }'
    '[data-testid="stToolbarActions"] { display: none !important; }'
    '#MainMenu { visibility: hidden !important; }'
    # ツールバー自体は消さない：サイドバーを開くボタンが中にあるため。
    # 透明化して操作だけを通し、開閉ボタンだけを押せる状態で残す
    # （以前はツールバーごと隠していたため、プレイ中にサイドバーを
    # 開く手段がなくなっていた）。
    '[data-testid="stToolbar"] {'
    ' background: transparent !important; box-shadow: none !important;'
    ' pointer-events: none !important; z-index: 1000002 !important; }'
    '[data-testid="stToolbar"] [data-testid="stHeaderLogoContainer"] {'
    ' display: none !important; }'
    '[data-testid="stToolbar"] [data-testid="stExpandSidebarButton"], '
    '[data-testid="stToolbar"] [data-testid="stSidebarCollapsedControl"], '
    '[data-testid="stSidebarCollapsedControl"] {'
    ' pointer-events: auto !important; visibility: visible !important; }'
    # バージョンによっては開閉ボタンがヘッダー内にあるため、その場合だけ
    # ヘッダーを透明で残し、ボタンだけ押せるようにする
    'header[data-testid="stHeader"]:has([data-testid="stExpandSidebarButton"]), '
    'header[data-testid="stHeader"]:has([data-testid="stSidebarCollapsedControl"]) {'
    ' display: block !important; background: transparent !important;'
    ' box-shadow: none !important; pointer-events: none !important;'
    ' z-index: 1000002 !important; }'
    'header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"], '
    'header[data-testid="stHeader"] [data-testid="stSidebarCollapsedControl"] {'
    ' pointer-events: auto !important; }'
    # ページスクロールも滑らかにする
    '[data-testid="stMain"] { scroll-behavior: smooth; }'
    # メイン領域の最大幅と余白を無くし、表示領域いっぱいに広げる
    '[data-testid="stMain"] .block-container, '
    '[data-testid="stMainBlockContainer"] {'
    ' max-width: 100% !important; padding: 0 !important; }'
)
_PLAY_FULLSCREEN_CSS_BY_KIND = {
    # 写真シナリオ（IGコンポーネント）：iframe自体を画面全体に固定表示する。
    # プレイ中はタイトル・ID表示も隠れる（物語は枠の中で完結する）。
    "photo_component": (
        'iframe[data-testid="stCustomComponentV1"] {'
        ' position: fixed !important; inset: 0 !important;'
        ' width: 100% !important; height: 100vh !important; height: 100dvh !important;'
        ' border: none !important; background-color: #ffffff; z-index: 1000000; }'
        # 開いたサイドバーが固定表示のコンポーネントに覆われないようにする
        '[data-testid="stSidebar"] { z-index: 1000001 !important; }'
    ),
    # 写真シナリオ（従来描画フォールバック）：Instagram風フレームを全幅にする
    "photo": (
        '[data-testid="stMain"] .ig-phone {'
        ' max-width: none !important; margin: 0 !important; border: none !important;'
        ' border-radius: 0 !important; box-shadow: none !important; }'
        '[data-testid="stMain"] .ig-choicebar, '
        '[data-testid="stMain"] .ig-sharebar { max-width: none !important; }'
        '[data-testid="stAppViewContainer"] [data-testid="stMain"] .stButton {'
        ' max-width: none !important; }'
        # 広い幅ではWeb版レイアウトの中央列の幅に戻す（メインCSSより優先）
        '@media (min-width: 1024px) {'
        ' [data-testid="stMain"] .igw .ig-phone {'
        ' max-width: 630px !important;'
        ' border-left: 1px solid #dbdbdb !important;'
        ' border-right: 1px solid #dbdbdb !important; } }'
    ),
    # 鍵垢シナリオ：X風フレームを全幅にする（場面によってフレームが
    # 縦に複数並ぶため、高さは自然なままにする）
    "locked": (
        '[data-testid="stMain"] .x-phone {'
        ' max-width: none !important; margin: 0 !important; border: none !important;'
        ' border-radius: 0 !important; box-shadow: none !important; }'
        '[data-testid="stMain"] .x-composebar, '
        '[data-testid="stMain"] .x-choicebar { max-width: none !important; }'
        '[data-testid="stAppViewContainer"] [data-testid="stMain"] .stButton {'
        ' max-width: none !important; }'
        # 広い幅ではWeb版レイアウトの中央列（タイムライン）の幅に戻す
        '@media (min-width: 1000px) {'
        ' [data-testid="stMain"] .x-web .x-phone {'
        ' max-width: 600px !important;'
        ' border-left: 1px solid #eff3f4 !important;'
        ' border-right: 1px solid #eff3f4 !important; } }'
    ),
    # ゲームシナリオ：フォートナイト風フレームを全幅にし、高さも画面を活かす
    "game": (
        '[data-testid="stMain"] .fn-frame {'
        ' margin: 0 !important; border: none !important; border-radius: 0 !important;'
        ' box-shadow: none !important; min-height: 68dvh; }'
    ),
}


def _play_fullscreen_css(kind):
    """プレイ画面専用の全画面化CSSを差し込む（プレイ中のみ有効）。"""
    css = _PLAY_FULLSCREEN_CSS_COMMON + _PLAY_FULLSCREEN_CSS_BY_KIND.get(kind, "")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _scroll_parent_to_top_once(marker):
    """画面に入った瞬間だけ、親ページを一番上までスクロールさせる。

    marker（画面名＋シナリオ＋試行回数）が前回と変わったときだけ
    小さなJSを差し込む。同じ画面での再描画（解説の折りたたみ開閉など）
    では発火しないので、読み進めている途中で先頭に戻されることはない。
    """
    if ss.get("_scrolled_marker") == marker:
        return
    ss["_scrolled_marker"] = marker
    # 以前は 0/60/300ms の3回だけ先頭に戻していたが、物語スタイルの解説で
    # ページが重くなり、Streamlit側の描画確定（スクロール位置の復元）が
    # それより後に起きると、戻した位置が上書きされて途中から開いて
    # しまった。そのため、描画が落ち着くまでの約2.4秒間、間隔を空けて
    # 繰り返し先頭に戻す。あわせてスクロールアンカリングを無効化し、
    # ユーザーが自分でスクロールし始めたら、それ以上は引き戻さない。
    _components.html(
        "<script>"
        "(function(){"
        "var p=window.parent;if(!p)return;"
        "var d=p.document;"
        "try{"
        "if(d&&!d.getElementById('muse-anchor-fix')){"
        "var st=d.createElement('style');st.id='muse-anchor-fix';"
        "st.textContent=\"[data-testid='stMain'],"
        "[data-testid='stAppViewContainer']{overflow-anchor:none !important;}\";"
        "d.head.appendChild(st);}"
        "}catch(e){}"
        "var stopped=false;"
        "function stop(){stopped=true;}"
        "try{"
        "p.addEventListener('wheel',stop,{passive:true,once:true});"
        "p.addEventListener('touchmove',stop,{passive:true,once:true});"
        "p.addEventListener('keydown',stop,{once:true});"
        "}catch(e){}"
        "function t(){"
        "if(stopped)return;"
        "try{"
        "p.scrollTo(0,0);"
        "if(d){"
        "if(d.documentElement)d.documentElement.scrollTop=0;"
        "if(d.body)d.body.scrollTop=0;"
        "var sels=['[data-testid=\"stMain\"]',"
        "'[data-testid=\"stAppViewContainer\"]','section.main'];"
        "for(var i=0;i<sels.length;i++){"
        "var el=d.querySelector(sels[i]);if(el)el.scrollTop=0;}"
        "}"
        "}catch(e){}}"
        "t();"
        "var times=[60,150,300,500,800,1200,1800,2400];"
        "for(var i=0;i<times.length;i++)setTimeout(t,times[i]);"
        "})();"
        "</script>",
        height=0,
    )


def _fit_photo_iframe_to_sidebar():
    """写真シナリオのプレイ中、コンポーネントiframeの表示位置を調整する。

    全画面化CSSでiframeを画面全体に固定表示しているが、開いたサイドバー
    （z-indexでiframeより手前）があると、iframe左端のInstagram Web版
    ナビ列（245px）がサイドバー（約336px）の裏に隠れて見えなくなって
    いた。そのため、サイドバーが開いている間だけiframeをサイドバーの
    右端から始まるようずらし、ナビ列が見える状態にする。サイドバーの
    開閉やリサイズには、親ページ側に残したタイマーで追従する。
    狭い画面（スマホ）ではサイドバーは一時的な重なり表示なのでずらさない。
    """
    _components.html(
        "<script>"
        "(function(){"
        "var p=window.parent;if(!p)return;"
        "var d=p.document;"
        "function fit(){"
        "try{"
        "var ifr=d.querySelector('iframe[data-testid=\"stCustomComponentV1\"]');"
        "if(!ifr)return;"
        "var off=0;"
        "if(p.innerWidth>=768){"
        "var sb=d.querySelector('[data-testid=\"stSidebar\"]');"
        "if(sb){"
        "var r=sb.getBoundingClientRect();"
        "if(r.width>0&&r.right>0&&r.width<p.innerWidth*0.5){"
        "off=Math.round(r.right);"
        "}"
        "}"
        "}"
        "ifr.style.setProperty('left',off+'px','important');"
        "ifr.style.setProperty('width','calc(100% - '+off+'px)','important');"
        "}catch(e){}"
        "}"
        "fit();"
        "try{"
        "if(p.__museIgFitTimer)p.clearInterval(p.__museIgFitTimer);"
        "p.__museIgFitTimer=p.setInterval(fit,400);"
        "p.addEventListener('resize',fit);"
        "}catch(e){}"
        "})();"
        "</script>",
        height=0,
    )


# ============================================================
# 表示用ラベル（子ども向けの呼び方）と先生用ダッシュボード
#   ログCSVに記録される結末ラベル文字列（「罠にかかった」等）は
#   測定データなので一切変えず、画面表示のときだけ読み替える。
# ============================================================
OUTCOME_DISPLAY = {
    "trap": "アウト",
    "caution": "間一髪",
    "safe": "セーフ（回避）",
}


def outcome_display_label(outcome):
    """内部の outcome（trap/caution/safe）を、子ども向けの表示名に読み替える。"""
    return OUTCOME_DISPLAY.get(outcome, "")


def outcome_from_log_label(label):
    """ログCSVの結末ラベル文字列から、内部の outcome カテゴリに戻す（集計用）。

    ログの文字列そのものは変えず、集計のときだけ対応付ける。
    シナリオ3の間一髪は「回避できた（1つだけ答えた）」と記録されるため、
    その文字列も間一髪として数える。
    """
    s = str(label)
    if s.startswith("罠にかかった"):
        return "trap"
    if s.startswith("間一髪"):
        return "caution"
    if s == "回避できた（1つだけ答えた）":
        return "caution"
    if s.startswith("回避できた"):
        return "safe"
    return None


def _can_view_teacher_summary(user_id):
    """先生用集計を表示してよいIDか（本人用0601 と 先生用ID帯9001〜9010）。"""
    s = str(user_id).strip()
    if s == "0601":
        return True
    return s.isdigit() and 9001 <= int(s) <= 9010


def _outcome_pie_figure(counts, colors):
    """結末の内訳の円グラフ（matplotlib）。使えない環境では None を返す。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
    except Exception:
        return None
    # 日本語ラベルが文字化けしないよう、同梱の日本語フォント
    # （Noto Sans CJK JP のサブセット）を優先して使う。無い環境では、
    # インストール済みの日本語フォントから探す。
    try:
        _bundled_font = os.path.join(
            BASE_DIR, "assets", "fonts", "NotoSansCJKJP-subset.otf")
        if os.path.exists(_bundled_font):
            font_manager.fontManager.addfont(_bundled_font)
            matplotlib.rcParams["font.family"] = "Noto Sans CJK JP"
        else:
            available = {f.name for f in font_manager.fontManager.ttflist}
            for cand in ("Noto Sans CJK JP", "Noto Sans JP", "IPAexGothic",
                         "IPAGothic", "TakaoGothic"):
                if cand in available:
                    matplotlib.rcParams["font.family"] = cand
                    break
    except Exception:
        pass
    labels, sizes, cols = [], [], []
    for oc in ("trap", "caution", "safe"):
        if counts[oc] > 0:
            labels.append(outcome_display_label(oc))
            sizes.append(counts[oc])
            cols.append(colors[oc])
    fig, ax = plt.subplots(figsize=(3.2, 3.2))
    ax.pie(sizes, labels=labels, colors=cols, autopct="%1.0f%%",
           pctdistance=0.75, startangle=90, counterclock=False,
           textprops={"fontsize": 11})
    ax.set(aspect="equal")
    fig.tight_layout()
    return fig


def render_teacher_dashboard(first):
    """先生用ダッシュボード：シナリオごとの結末の内訳（円グラフ＋表）。

    初回（1回目）の試行のみ・クラス全体の集計のみ（個人が特定できる
    形にはしない）。この関数が呼ばれるたび（＝ページを開くたび）に、
    その時点までのログで集計し直す。
    """
    import pandas as pd

    fin = first[first["場面/段階"] == "結末"]
    st.subheader("結末の内訳（初回のみ）")
    st.caption("ページを開くたびに、その時点までの記録で集計し直しています。")
    if fin.empty:
        st.write("まだ記録がありません。")
        return
    colors = {"trap": "#dc2626", "caution": "#d97706", "safe": "#128a5c"}
    for sid, sc in SCENARIOS.items():
        sub = fin[fin["シナリオID"] == sid]
        st.markdown(f"**{sc['title']}**")
        if sub.empty:
            st.write("まだ記録がありません。")
            continue
        counts = {"trap": 0, "caution": 0, "safe": 0}
        for label in sub["選択内容"]:
            oc = outcome_from_log_label(label)
            if oc in counts:
                counts[oc] += 1
        total = sum(counts.values())
        if total == 0:
            st.write("まだ記録がありません。")
            continue
        rows = [{
            "結末": outcome_display_label(oc),
            "人数": counts[oc],
            "割合": f"{counts[oc] / total * 100:.0f}%",
        } for oc in ("trap", "caution", "safe")]
        col_chart, col_table = st.columns(2)
        with col_chart:
            fig = _outcome_pie_figure(counts, colors)
            if fig is not None:
                st.pyplot(fig)
            else:
                st.caption("（グラフを表示できない環境です。右の表をご覧ください）")
        with col_table:
            st.dataframe(pd.DataFrame(rows), use_container_width=True,
                         hide_index=True)


# ============================================================
# 画面1：ID入力
# ============================================================
if ss.screen == "id":
    st.title("被害疑似体験シミュレーター")
    st.markdown(
        '<div class="story">これから、ネットで起こるかもしれない出来事を、'
        "物語の中で体験してもらいます。\n"
        "いつも通りの気持ちで選んでください。</div>",
        unsafe_allow_html=True,
    )
    st.write("")
    user_id = st.text_input("IDカードの番号を入力してください（名前は入力しないでください）")
    if st.button("はじめる", use_container_width=True):
        if user_id.strip() == "":
            st.warning("IDカードの番号を入力してください。")
        else:
            ss.user_id = user_id.strip()
            ss.screen = "select"
            st.rerun()

# ============================================================
# 画面2：シナリオ選択＋集計
# ============================================================
elif ss.screen == "select":
    st.title("シナリオを選んでください")
    st.write(f"あなたのID： {ss.user_id}")
    _id_class = classify_id(ss.user_id)
    if _id_class and _id_class[2]:
        st.info(_id_class[2])
    elif _id_class is None:
        st.caption("※番号がちがうかもしれません。IDカードの番号をもう一度見てください。")
    for sid, sc in SCENARIOS.items():
        done = count_finished_attempts(ss.user_id, sid)
        label = sc["title"] + (f"（挑戦ずみ：{done}回）" if done else "")
        if st.button(label, key=f"sel_{sid}", use_container_width=True):
            start_scenario(sid)
            st.rerun()
        st.caption(sc["desc"])
    st.write("")
    if st.button("IDを入力し直す", use_container_width=True):
        ss.screen = "id"
        st.rerun()

    # ---------- 簡易集計（初回のみ対象） ----------
    if _can_view_teacher_summary(ss.user_id):  # 先生用集計は本人用ID（0601）と先生用ID（9001〜9010）のときだけ表示
        with st.expander("集計を見る（先生用）"):
            if not os.path.exists(LOG_FILE):
                st.write("まだ記録がありません。")
            else:
                import pandas as pd

                df = pd.read_csv(LOG_FILE, encoding="utf-8-sig", dtype=str).fillna("")
                first = df[df["試行回数"].str.contains("初回")]
                if first.empty:
                    st.write("まだ初回の記録がありません。")
                else:
                    st.subheader("シナリオごとの引っかかり率（初回のみ）")
                    rows = []
                    fin = first[first["場面/段階"] == "結末"]
                    for sid, sc in SCENARIOS.items():
                        sub = fin[fin["シナリオID"] == sid]
                        total = len(sub)
                        trapped = int((sub["罠にかかったか"] == "はい").sum())
                        rows.append({
                            "シナリオ": sc["title"],
                            "体験した人数": total,
                            "罠にかかった人数": trapped,
                            "引っかかり率": f"{trapped / total * 100:.0f}%" if total else "―",
                        })
                    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

                    st.subheader("場面（罠）ごとの引っかかり率（初回のみ）")
                    rows = []
                    acts = first[first["場面/段階"] != "結末"]
                    for (sid, stage), sub in acts.groupby(["シナリオID", "場面/段階"], sort=False):
                        total = len(sub)
                        trapped = int((sub["罠にかかったか"] == "はい").sum())
                        rows.append({
                            "シナリオ": SCENARIOS[sid]["title"],
                            "場面/段階": stage,
                            "選んだ人数": total,
                            "危険な選択をした人数": trapped,
                            "割合": f"{trapped / total * 100:.0f}%" if total else "―",
                        })
                    if rows:
                        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
                    else:
                        st.write("まだ場面ごとの記録がありません。")

                    # ---------- 結末の内訳ダッシュボード（円グラフ＋表） ----------
                    render_teacher_dashboard(first)

# ============================================================
# 画面3：物語を進める
# ============================================================
elif ss.screen == "play":
    sc = SCENARIOS[ss.scenario]
    node = sc["nodes"][ss.node]
    _component_handled = False
    if ss.scenario == "photo":
        # 写真シナリオは、物語も選択もスマホ枠の中で完結させる専用
        # コンポーネントで描画する（使えない場合は従来描画に戻す）。
        # v12: プレイ中はタイトル・ID表示を出さず、コンポーネントを
        # ブラウザ画面いっぱいに広げる（全画面化CSSはプレイ中のみ有効）
        if USE_IG_PHOTO_COMPONENT and _IG_PHOTO_COMPONENT is not None:
            _play_fullscreen_css("photo_component")
            _fit_photo_iframe_to_sidebar()
            _component_handled = render_photo_play_component(ss.node, node)
        if not _component_handled:
            _play_fullscreen_css("photo")
            render_photo_play(ss.node, node)
    elif ss.scenario == "locked":
        st.title(sc["title"])
        st.caption(f"ID：{ss.user_id}　／　{ss.attempt}回目の挑戦"
                   + ("（初回）" if ss.attempt == 1 else ""))
        # v12: X風フレームをメイン領域いっぱいに広げる（プレイ中のみ）
        _play_fullscreen_css("locked")
        render_locked_play(ss.node, node)
    elif ss.scenario == "game":
        st.title(sc["title"])
        st.caption(f"ID：{ss.user_id}　／　{ss.attempt}回目の挑戦"
                   + ("（初回）" if ss.attempt == 1 else ""))
        # v12: フォートナイト風フレームをメイン領域いっぱいに広げる（プレイ中のみ）
        _play_fullscreen_css("game")
        render_game_play(node)
    else:
        st.title(sc["title"])
        st.caption(f"ID：{ss.user_id}　／　{ss.attempt}回目の挑戦"
                   + ("（初回）" if ss.attempt == 1 else ""))
        story_box(node["text"])
    if not _component_handled:
        st.write("")
        for i, choice in enumerate(node["choices"]):
            if st.button(choice["label"], key=f"ch_{ss.node}_{i}", use_container_width=True):
                choose(choice)
        if ss.node_path:
            st.write("")
            if st.button("← 前の場面に戻る", key=f"back_{ss.node}",
                         use_container_width=True):
                go_back_one_scene()

# ============================================================
# 画面4：結末
# ============================================================
elif ss.screen == "ending":
    sc = SCENARIOS[ss.scenario]
    st.title(sc["title"])
    if ss.scenario == "game":
        render_game_ending()
    elif ss.scenario == "photo":
        render_photo_ending()
    elif ss.scenario == "locked" and ss.ending_node in ("end_trap", "end_trap_light"):
        render_locked_ending()
    # 結末画面では判定（罠にかかった／間一髪／回避できた）や危険度を
    # 明かさず、物語の結末そのものだけを見せる。何が起きていたかは、
    # 解説画面の冒頭で後から明かす（普段通りの行動をしてもらう設計に
    # 合わせ、子どもに「引っかかった」と先に教えないため）。
    # ※ログに記録される結末ラベル・罠フラグ・内部の outcome 判定は不変。
    st.markdown(f'<div class="story">{ss.ending_text}</div>', unsafe_allow_html=True)
    st.write("")
    st.info("物語の中では、この結末は取り消せません。でも大丈夫。これは練習です。"
            "次は「解説」を見て、どうすればよかったか確認しましょう。")
    if get_aftermath_scenes():
        if st.button("その後を見る", use_container_width=True):
            ss.aftermath_step = 0
            ss.screen = "aftermath"
            st.rerun()
    elif st.button("解説を見る", use_container_width=True):
        ss.screen = "explain"
        st.rerun()

# ============================================================
# 画面4.5：失敗の「その後」（v6・演出専用、記録には影響しない）
# ============================================================
elif ss.screen == "aftermath":
    sc = SCENARIOS[ss.scenario]
    st.title(sc["title"])
    st.subheader("その後…")
    scenes = get_aftermath_scenes()
    step = min(ss.aftermath_step, len(scenes) - 1) if scenes else 0
    for i in range(step + 1):
        when, render_fn = scenes[i]
        _after_head(when)
        render_fn()
        st.write("")
    if scenes and step < len(scenes) - 1:
        if st.button("次へ", use_container_width=True):
            ss.aftermath_step = step + 1
            st.rerun()
    else:
        if st.button("解説を見る", use_container_width=True):
            ss.screen = "explain"
            st.rerun()

# ============================================================
# 画面5：解説＋リトライ
# ============================================================
elif ss.screen == "explain":
    # 解説画面に入った直後は一番上から表示する（下へ読み進める前提）
    _scroll_parent_to_top_once(("explain", ss.scenario, ss.attempt))
    sc = SCENARIOS[ss.scenario]
    st.title("解説")
    st.info("これは「油断に気づく」ための練習です。アウトになったとしても、"
            "責めるためのものではありません。本番で失敗しないために、"
            "ここで気づくことが大事です。")
    # 結末画面では明かさなかった結果を、ここで初めて伝える
    tps = applied_turning_points()
    _explain_intro(tps)

    # ---- あなたの選んだ道（タイムライン＋危険度ゲージ） ----
    st.subheader("あなたの選んだ道")
    render_timeline()

    # ---- 情報の組み合わせ図 ----
    if ss.scenario == "game":
        st.write("")
        st.subheader("集まった情報の組み合わせ")
        render_game_combo()
    elif ss.scenario == "photo" and ss.ending_node in ("end_trap", "end_caution"):
        st.write("")
        st.subheader("情報の組み合わせ")
        render_photo_combo()

    # ---- 分かれ目だった場面 ----
    st.write("")
    st.subheader("分かれ目だった場面")
    if EXPLAIN_STORY_STYLE:
        # v13：場面を各シナリオの画面で再現し、注釈吹き出しで振り返る
        render_explain_turning_points_story(tps)
    elif tps:
        if ss.scenario == "photo":
            st.image(PHOTO_ZOOM_IMG,
                     caption="写真の背景を拡大すると…わくわくランドの看板の文字がはっきり読めてしまいます",
                     use_container_width=True)
        for tp in tps:
            st.markdown(
                f'<div class="tp-card"><div class="tp-title">★ {tp["title"]}</div>'
                f'何が起きたか： {tp["what"]}<br>'
                f'どうすればよかったか： {tp["better"]}</div>',
                unsafe_allow_html=True,
            )
            if tp.get("alt"):
                with st.expander("👀 別の選び方をしていたら…"):
                    st.write(tp["alt"])
    else:
        st.write("今回の道では、大きな分かれ目はありませんでした。"
                 "その慎重さが、あなたを守りました。")

    # ---- 本当の世界だったら ----
    st.subheader("本当の世界だったら")
    if EXPLAIN_STORY_STYLE:
        # v13：各シナリオの画面の中で、吹き出しの連なりとして見せる
        render_explain_real_world_story(sc)
    else:
        story_box(sc["real_world"])

    # ---- まとめカード（詳細な解説文は折りたたみに圧縮） ----
    st.write("")
    points = "".join(
        f'<div class="sc-item">✅ {_html.escape(p)}</div>'
        for p in sc["summary_points"]
    )
    st.markdown(
        '<div class="summary-card"><div class="sc-title">📌 今日のまとめ</div>'
        f'{points}</div>',
        unsafe_allow_html=True,
    )
    with st.expander("くわしい解説を読む"):
        st.markdown(f'<div class="story">{sc["explanation"]}</div>',
                    unsafe_allow_html=True)

    st.write("")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("もう一度挑戦する", use_container_width=True):
            start_scenario(ss.scenario)  # 完了回数が増えているので試行回数も増える
            st.rerun()
    with col2:
        if st.button("シナリオ選択に戻る", use_container_width=True):
            ss.screen = "select"
            st.rerun()
