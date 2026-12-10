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
                    "夏休み。友だちのみんなと、バスに乗って「わくわくランド」に遊びに行きました。\n\n"
                    "入り口で、ゆいが撮ってくれた写真、すごくよく撮れています。\n\n"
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
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAcFBQYFBAcGBgYIBwcICxILCwoKCxYPEA0SGhYbGhkWGRgcICgiHB4mHhgZIzAkJiorLS4tGyIyNTEsNSgsLSz/2wBDAQcICAsJCxULCxUsHRkdLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCwsLCz/wAARCAKbA+gDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDj9G1m102K8i1G0+2WqYCuBgqfQ02w8aOhvdN03RmuHuYyLd7eRhJFznPH3vxrhrmW6vmaWRzGh6IDwa0/Ct82na7bvEzxMnLSKcNt7iuBPls2aXa0JNWhvJLea6nt23MR50jE7gf9oHkGvRPh7B4b8N6Ra61JNDJcSKVlOdzRSc4+XsCO9ZmrePbfVdG1Oy1LSIp5poWhin4V05+Un1xVjwbq6S+BEsLLwjY6jdQyfZ5bqaZVJLH5TjGe+M12UvZwb5HcxnzTVmrGFYFtZ1iQX9slxLPIVhkmkAQZJO059ulYCRznUD9nlKw2jhZGBB25OOPWuhi0PXtWt7iOCxggt97xMMfIjDqCe2MVheH9S07TodTtNUHyzQ4hdYwxEitkDPYHmvMVOTu5G97bHVeLvstt4J07VLO+lST7V+6jaQ7ztz85H8JzXmkEN7resGWQtNKz7j3ySa7FLGLxDbGNbZjlj5PlMWIHc1Ts9Lm0GcXdvMJ4VYN5sZ9Dk/jWtOvGS5bWFy2OotBqSWyWVpYAXWnOjxyk7fsxB+YsT2PpW/q91e+LLWCytGRzcnE8tkdx2rwwwelctr/iCO517+0bOC5ntL3BaOWTaZCPvZx2qpo+v2mh+Kpb63tLyCyc/wDHqs5DKxHr3Ga0hN03yqVu/mZSXNq1qeuaR4Z0jwvpn2awtd0k4wTJy7n3PYVt26COLDEFzyxA4rkdF8dWuqXdpAAhmm/10zvgJ6L9a7PbivqqFSE4e4ePUjJSvINuRxTWBNOAPamsdoJPQVqZtoq3+m2mqWT2l7As8D43I3Q0R6dApS2WMJbLC0XlKMAg9q5ef4hlNUNtZ6Fe3katt8xFI3e6jHNb0mvIdNnuooJUuI0GbeVdroScDI9PeueNanNtLc0cJKxjeIPDMcjLaeHpBaTM3+kiN9uFK4yw71g6hIfAN1bx6lIb6z+zGG3VB/rCDnDjv9a6abxVoPh+P7NHcJd3rnfKY2B3N3Jb+lY/ie48NeMbewluNSSyjs51kleQ8MndR79K86tOgpWhJcx001Nr3loYsvia61q/fQBbra2d3GENtJGzvDn6dveu2/tW50nWLTRZdJis9KKCKO5aUEOccLjtmuOuvFa6JdJcaRcReW4eAzyx5JXOU569DVDWdau9Y8Ny315eyXFvBIohO5VLMepx1x71isSovRtv8PQ29hzdLHY6za+FfClzNe3MRWK+OySNRuCMuTnHv0qh4Tn0PT47zX7v7NptxdsTDAXGYoj0wvv1riLawvfEWl3Or3yTGztExAzMAruOcN3biktrfXdXln1TTtNDJDGFYIm4BSMcA9ayniGpqUY+iNFTSjZsv+KvEGnWd35Hh0SWisCtxOhws4POKwrC/tGWe3mtYtlw6gSk4EVafg+0tJ/EFpBq9sZ7cSFfnBOx+24ema9UXw7pFta3ENppMZSV/NO9MIrY68/yqKeGni06knbyIlVVJ8qR5b4f1MDxGLK5kgjFurKk0n3OOQa6jWvETaj4fsb2AsbmNjHLNEmEiIOR9KoeKtL8PX+qaW0UwOozQuLsA4G5RhRj1z0FXvCFyvhu5ttJ1SLcurx8hh8ysOMMPpXG8OknC9od/PodHM97anS+G9ZvdV06UPNDcXiqDFkbRJxzV2wuzqMRNza/Z7m3fa8bclT6g+lcY+jaj4c8RT2li7m04ljmVc+WWPCn8eK7LT7w3ZjlktykkkQzIBxuHVT7ivUynGSqv2c5Xa+5+ZxYuhyLmSLh60U7rRivpTzLADgU4HimgZp3NSC0AGno3PWo8EUZwaLAtC0JMCpUmGOaohjUinNZuJopFvzQaY5HtmoxxSMRilYptjX5qMjmn5zQV4q0ZNEJ4NITml25NG2tCRlIFqTFG2gVhAuRRtp2DmlxSAbSgZNLilAoGN20EU/FJtFIBmKXbTxijFFx2I8YoxUpFJtouIjwKXbT8e1Lii47EYWlxzTwMml24pXCwzFJjmpcZo2UXCxGBS7TUgSnFBSuOxDtpMc1Nso2UXCxFtpcU/bUsVtJMcRRtIQMkKM0m7DSK3NKKzbfVbhvFs+nmzjmtoY8n95h92M8DFaoG5QwUrkZwe1ZQqxm3FdDWVKUIqT6j1bFSLKw71EAcUVo0Smyws5z1qYy1TFPEh9ahxLUi0snWgsPSq6HJqwVwtS1YtO5GzZ6UwgUr9ajJOapIlyEcc8UzBFPLU3JI6VexkxB1p1IKUUDTFBIqRJiKjPK03GOlJxTHz2J3nL1H5h6U2kOaSikJybFLGm0uDSVQgozS0uOKBDOtBFOxSmgYzFLilAp2KAQwCnYpcU4CkMMUlOx7UY4pXGNxzS4pR1p2KLgMxntQSqIWYgKoyT7U/FKVGORmkwscbqfhrWPEs011ea5c6PpoGYoIPlfaOrOff0rzxL2Xxlq8XhDw/BFBpEbsY5pk8yUKDl5WY88+nuK9i8VJNN4P1ZICfNa2cLjr0rlPhp4Gl0jwxqMt8Da6hqcJRH7wx4457HPJ/CvMxFJymorZ7nVSlyxucN4i1I+DPE1/p3h+eK5sGtUtZo5lEiFgBuP1z1+prD8P+KLE+MVv9btEWBpWnkighAjdgvyJgfw5AzUOradLZ3z2ywy9CyEjPmKCQXHscE5qhpOl3OrajFbQcNKTsZuBwOea8eVSUpNNfI7opJXM29nN7rMswTaHcthRgDJzge1TSW80JzJGVYnv1rpfEPhxPDMEVw0wmZ8IylcYPqD3rCa6Ekbyysp5AUA5NZz5k7WLSI7rzVYwzK0ci9VYYIrTvLyO7dZ9SkF3cyxBchwvlngLnHHQVhfaLm6vJJpi8xY4MjEnn610b6it6mlaVLpSLYRTKzxwKWmmyRu+bqc44FNRV+Vuwn3FgtbXwr40gi1a7ha3MRkdrErcD51OE54zzz6VqfEB7e6FmyaQ1pJ5Y33DuhM+AAPufKAAK9F1Dwj4O1vwLf3+m27TRWtqWg5CeSQOAQOd3rmsj4i+GNUHgHTbmLV0udJsoYiqTlS5dhyFYDkD0NehOi4U2ovQwU02czY+JdCHwl/seRmh1izufNtyy5LZOSUIHH41xXihre/uzqtuhheZ8PCWLsMAfMWPUk5NKLK7kvobN4j5rFVROh+bp/Or+qw3tjcyaNqEapJZO0bIAPlPfkda4pVpOzfQ2ikmZelXtzbSxSRXMiSwMHgkB5jI9K6m98W6zqOjjTLmVWiMnnOVGGkPqx71xYjkhk2kgqp/Suk0TxBc6G80ttDbymeB7c+bH5hAbrgevvVSu17rtcucU1cls7zWtYhGgaask0Lyeetuh6so6jPSuw1PwroHhrw6J9e1JpdavQvkxSBv3b9TuUcsvbNbPwSto5dP1Of+yWuJElQwTiMAgkYIDnp7/Wu/wBM+Hif8JCus6hHDcajKWeW6k/eGMdFjjB4GB3xXVQoL2ak9X5nLKT5rI+e7nw1M5EFmZrvUIIWnvrRYCptACP++lwQciucmtbnS9VhuJInjR8SIWBXcPUV7p4Q8BXU/wAStcubs3dnFAXUSwybC7O2QPcbeSOnIrZ+Jvw2udb8KtLHewyy6dFmJpYQjCNQSV3Lx+lY+xbu0reR0Rklozn/AAHoOmXfhC/8SXs5tLn7QzLe7jmFVUfdPfkmvNdc8Ta74g1iUvqVzqDKWMbhdvygddo6cVDoniq6m0NfCt9ftb6YJGmAVNxduy/nWrqTafcaMi+HdJuIo7NAb29kOHdm4wcHge1Y1aiUVBdBctmcNqMLrODM25iBmtHTr2IWqRMpBj+4V9c9DVbU4JlTMu1j1JB6VZ8LLp51POpTyQwLGzKyR78vj5QRkcE96TXNTNkrHdL4btG8HWnizdeKFujDN5gTYR6KOT074xmvPdS1i9hmubOxu7iCxmyvkCTjYTnafWtzV9fvF0OSzguZVsjw0W75WOc9PrXHwxtJKWk5J61nh78t2KybNHQpEt9WtZJooZESRSVmGY+vVvairNpbI8bEypGQu7kHn2oodXUmWrFmLW180JZNyMRuHzKfp7Utmz2t208eyQgchhnNdPf+Dry2uFuLWBr22wHIPUeor0nwtp2gzwRapDpP2WG9uE2pOgIR1BBA9ia2oYZ1pON7EVKns9WeTCW1vYp5L+OaTEDCJoiAyuB8pI7j1qHwplbwSvqE2mW8zeVNcR84GCQCO/Ir6C1K20CziuEltrKC5aFyAEG7GDzgdBXknwx8F6Z4z8N6glxcyW99byDynjPQY7juM1u8HOk1GLuyIVlJOT0Mzw698lpcSyatdRaXLciO6WNiHl3E5Zc9/WsPxPpun6Lriw21w9xauVdXYDeFPqPWvafDmjC3+F97YapJF5SCZJXA5Uox+YflXhqxwapquI2ZhnAJHJ96irSdJJPW/wCBdKXPLQ09JuZYNT36bc5CgurA7cjuprrbzxS4s7S3fw1p0MbEXIdYtgK4IwV79etdV4Z8N6bpHgeW1fAn1GNv3mzOSRgAGvOtQ8M3Wi3titzM0lxMxKRLk5jHXiipQqYeF4dR+1jOVn0L0CWq6nE+j2vnXErhkspyHhPynJDf0qh/ZNzqGnvdmJI40nMcgDZeJx6j0rZ1Hw7L4ems9XWFZbW5jLtHnhSR+hp2lPput6MFtnW01OKVQ68kToW6t7iuKcZSlyTVpGnMlqnoU/D98dKfB8g22RK8Tj/WuvT6EV6xaeMdCvogyXu2TYGKFDx7Vy154Cgi0uZmurRWgYymWVthlBX7v0z0Nec6DrDW+ozo6olvL+73SZbygT97jriuqNXE4GPLoc0oU6zueqapPF4ouUbSfESWcluvMDuYuc/erb8PXdzLaS21/cW093bNtZopA25ccE+leK6npC3V5ezwXn2uzsk3STxYGewIBPIzRoY8TXel6qYXSKzhtlWVmj+Z8nChSOd1dGFxjc/aSWr8/wBDOpQXLyp6I9VtfFjeJNU1PSdMjWKKyQ+ZOsu2Rsddox+teRzSTXPiLUIdO+1+QzBwu9380DqSD1Gai0SPW9EnuNXsIpkWyby7iTbkLnqGHp617Xot9ojaZD4pnSO2hS0KGToAM8j35FaLmxW75WSrUtErmHcaJ4d8S+DIdcQLYzQp++e1QDaw6grXnvi6GOadLnTrpbzSo0Rd8Ue1FkPY+5rsLDQLzxlfX1zambQPDN1y6bsNdkZ+fH8INZMlxpfgm+l07Q3XxLcXMZjeEqWSJuzADgmipQU7Nxt5lRlyvRnU6JfeF/D2jWljqyW32sKry+eoYBiM9fpXnur+KtI8VeNAblmtdDsz5UEcEYBKA8tj3/lXTx+CfEXjJrafxLPFp1rEmxLaBBvx7/8A16yrv4ZanpeuRQafCLm1dxslP8I/2qqtTrciUY6f1uOnOnGV29S3r2251S2n0VNRvtNdllaNrVlRSMDgAYORXd/8J7o2iWLzf2RqNnGSGkYWRRc9M1vWcBsrKG3jbiJAuMcHFPNvBq1i8V3CPLf5WjkXJP4V1Roww95uVmzHmdV8qVzC0zVbG4eXVdI0G7uJrwh2dlEYJH1PFZ2q+Kdde7utLkhsrSUR5LjdIFBHTOAM12hFpp2neTEvksq4QPy34LXm+vtqWo6dcyRGWO083OXA3SHpxjtXJiMTNwtQXqddPCxTvUZwduLli0w8p7jOFdwcpg9VPrVu9Um9M9/PcR3aLvR0O5hJ2JJ7VZTS3tpmjG7Ab+IUvie0mlvwsaHLKFBx1wK8yWH5oKzO29nzHY6XqsHijTbL7dfy2twpWOXyxgSMDlcmu3iSa3Ztty7o3JVwG59a8v8AB1vdrZ3duqb18lZiD13A9q9A0fVJbyMpLb8oBn5sMPqDXRldCjh06co9ehji/aTtOMraGpvz9+CJvplTTS0H8UUsf+7hqTzof4jJH/vJ/hQNkh/dyo/sG5/I17idK/uzcf68zzH7R7wT/ryM3xBeR6fpPn29yFlaREUOnqa3fs/n6bZyRxMZGj3O23APvXHfECO6i8Mh4rNp2E8ZxnbjnrmtI3F3qWkaOFjk0eaKJyWNxgMvGRwf51z1qtWnUXI+Y1p04Tg+aNjdm0u7ihWVoH2MM5xmqRGDXEa34nt9EvZrzQ9R1LVbtcI8S3J8qJj6t3+gqXwd8T7281WK38TWluv2mQQxeXGCwP8AtDrRPMpUU3Uj9w45eqiTg7ep2WKVRiuf1X4haFaa3cWhgniEUmzcoDIfcd60bHxDpGpY+zX8LMf4GO1vyNexC84KaW55U3GEnBvY0Sxo3ZFLj8RTcUWC48cUFsdqbRjNAMTrQVzS8UtMkZjFLSinbRTuIZijFOxRilcBuKKdijFFwEFFLijBoGJijHNOwaUCi4DcUu2nYoAxSuMaBS7adRSuMQClxmlxxS4pDGhadgUqqWO0Ak0k7R2vNzNFB/10cL+lZVKsKavNpGtOlOo7QVxwWjbmoze2X2dporgXKqMkQ4P8zXM33jdwCmn2aKf+ek53Y/4CK8urnOEp/av6Hp0soxVT7NvU6sIT0FNklgtyBPKEJ6KAWY/gOaxPDN5qGpi4fUJvNVduwBAgHXsK6ERqBhVC/QV2YbE/WqSqx0TOTE4f6tVdKWrRTZ5ZA3kwsmejS8fjjr+dVrewvUnkZtWu5FZlcRMRsUjPTAHWtUx+lNRD5z56ACuiUIyXvanOpuO2hx2n6e1p471M+bJI00e5CDtK5U8VetDf6F4dvJ4bt7tURpYop28xVBUEj1zkHvVq0iD+Pph/0zUfpV+5s9+nXFofmzAU+vBFcdCEXVldaHRXlJUlYy9I8XaXrpSO1juI5hGHeN1Bwehx6/hW81rKFDbSQfavAHiMUgGWVlPBBwQa3dO8SeIbZQLTVJjt/gkO8frXuywsvsM8OONS+M9eKkcHikrzSHX/ABdLcyXUuoxRqeSsqAp+A7V2Hg7WL7WoZZtStY1gU7EkiJHmHuRntXPUpSpq7OqlXhVdom4pIPWphL8uOtNlWISYj8zb2ZlGP0qaPTrmSPzIo/NX1Tn9K53KPU6kpdCAnmm09kZWwwKn0NN2mqTT2IaY2lxS4oxTAbilxTu1GKLiG4oIxTqTFMBpFAFOxRjBoATHFG2n44pMUrjsMxTsZpwFLii4hhUilxTsUuKLgNC0Yp2KMVNxjcUoFLiimMKCOKKCMmpbGJ2peRS4NMaRI+XdUHqxxQMkHSlrFvvFugaaD9p1W2Ur/CH3N+QzXNX/AMXtFhDCxtbq9YdyBGv68/pQk2S5JHoKgEEEZB9az9Z1P7JA8EFlLqFwyEm3hI3YxnLei+teRaj8XfENyxFjBbWKHoQu9vzP+FYv/CR6vLpV5fXOryJLJKqA4w0ufv8AIHQDHHvXHjakqFPmSNqHLUlY1NW0Hxzq09xqxt/LkuE8iRklRQsRGNmM/KuO1TaLpsGj6YLd72B9YkPlw+XIJEgHUlR64ByfeuLk8ZaxaRpbrfNPZmXzXgyQr/7LEc8itTwnpc15qcGtxpFFbJcOjxh+YyykqoB5Ix/KvApxbkmep7qRoeI9DuNSvrSO71Vdrqw3yoFVcAt2+mK4KCEverkBUHPTrXp3inSNR1pLS20y1e5nWRWKp2BOMn0GTTfDvw2l8RW2pC5ka0udPf7OnoZQcnPsBx+Nb1Kc5zUYrcTmoxuzB0PwTqmsS39rb2xhksl8x45QVOeoAHqat2ngnxB/wkuiRsz2s94POjdDhoUB5J9Dj+dfQNrax2483YoneNElfu+0YGanKRtKsjIpdQQrEcgV2Qy6EbNvU5HXkz598eWF94U13U9J0q4ubfSrtI5ZUVjtfP8AeP1BrlL7xNrkvh2DQpJ2/s6HO1Mepzya+ntdstJu9MuX1ZIxa7QZmbjKqcgE14lpd7pep32t6cY/7O02WYeReXUO7Y/OMnsducL3rKvRcJ+7LRl05prVGFreq6Td+HbDULXR7qx1XiCWZSPs82xcFl7huma0PA+j6drupzXuvarHaRwjzpDKcmU54XHfNX/FN34Z07QtMi0ayGrq+Wa5uGbYpXgoFGAGPU/hTvD3hCTxB4FTU9HsP+JgskkEqvL8rDghlz0I6VyypOUvds32NVNJanD6lYz6jf315bWjNDExeTyUISNSeM+gpnh/W7nw/rVnqcAVprZt21hkOO6n6jivb/CPh7xH4SsEsryOzvtKv8i9i24kh3Dk7v4hXjPjHw9ceGPEFzYSLlEfdEw5DIeVP5VqqM6cVJ7lwqKd4n1h4c1Gx1XQ7O/05Y0trmMSKqAADPUcd85ro4UylfOfwR8cxafcjw7fy7Ybp82xPRJD1T8eo969L+J3xAl8FaIsdjGJNRugRHvUlEA6k/4e9dTqLk5jOMbOx20kaxyS3EJjSIZMsj8DI7/pXhXxT8cvNfx6bp+qw38MbeazQg7AOmxgDhvXNenWjWNza2qatqcWqanNAkv2ISKqDcAfljzjH1ya88+JE2i6Tpiab4csraCbUJn+1+Uo3bU5IHoCfzxWNaT9m2mNWueD6lbTxTm8iSRQHyH2kDPXrXq3wduNB8R3c2la1Ks0l0CUsncom8DO/AwG4z9MU2bwVdXnhjQ9Nhsbs32tzl0eZzHDCoGfu+u3nNc74n+E/ibwV/xN7R1u0s2Ekk1oxLWxB4LDr75rnpQlZOS2NOZPQ0fjBo+maHcaVbaXFHE32VlnVAQGYP8AK3PqK860uQR3Kec4RScEk9K1fFvjfUvGepi+1VYluPJWL92u0HHf6muakfEBUjpzmqmlO6RaulZm3r8bW12tsZAwAD/KeOelWbXw/cDTrO+ljZY71ysORgOBwSDWdoGl3niHVILGyge4uZfuxg8tgZPJ9hXpmieDfEd5f6L9uj+y2M0siRG4+UIy/eG3qCQDj1rnlTny8kFdj5lHdknhTwFY6ks15daxBp9lbJmZpCC5z/dB/nRTfiZo2o6Pcyt5KQaSsnlwbJAd2Rke9FcsYSguWpHUm6eqDwt4j1K514iQhbeVfkiAyAfSovFnjTXBPcaLbCK0skxEQq5LN1JB7fhUPgLSr2/8jUYTlovmWMfxe3NafjqNdT0eK6S3isb23nKukkZSSUHjOfukCu6HtVCVnawppacxZXWXg+FmqTQpLczGPYb9R+8V8gbZPwzg9DWb8KddTw/pMl1faa8dmxcQ6gkZ+V+pRiOCPr0rLk8XQ23heTRYrEIk8RW6ZZMCR/4W/CsDSPHGo+HdLvPD8TR3Wm3TB3ifp74PbPet1WUmnF7IzUNGj0Hxb4im0/4VPHcARXOu3MjxRA/MImcsW/LA/GuM+G+ktfeLdPAGcsWcf7OOTXNahq2oeI9TV7mVikfyxITlYkzwg9hXf6Xp/irwtokXiHSLSMxyRFXdk3mJP7xHoau/NJOWqQW5Iu27PbJrCGZYwUG2M5AHFQx6ZZR3n2v7NG1zt2+aw3MB6AnpXHaD8Q57nw9/aN1p8sgiXMrxgbZTn5tozkEeneup0bxHpfiG1E9hNnP8Djaw/A17cKsJ2seVKMkch8SdI1zVTZ2umxs9mw2siDhTnqfbFcDc6HPo1hd28/lRz2soH3/ncn+73Ir6A2YHXFeNNpjT+IvEGo3372Oyk3b25ySeAK8LNcPZe0jds78HUu+WWw42UeseBRf6nqkQvoJtihpMuU6bCP1rW8N/Da31PQVN0stvcSyZEpx8qg9h3yPWvPnuLjUtdFzHalVuJBGAP4iP619GWB2aZbKeqxhT+VTgqSxDbqR2Q8RLk+FnhGs+C57fRL7U7O7iurezujbtEn38A43H8addv4h8M+GNP1u3eazffslXsSD8pKmvUE0nT/Dlhq0emyo97euZDFN83X0X0rz/AF7x/DJo8GlvbDWLuTIeMx7UVweBjv8AhW/1WlSeujtoRGpOe2wzw7441DQ9DbUtVtor3StSlkLqoUSGU9QR3U1z48Rar4q1SK1t7KSawtnL2umxLujU5yA2Oo+tJpvhnUfFVvfagfLFzaSYawVdhVfZa9k0W+gsPC9pPp2lFG8rLW8UQQnHXrzmrhzT0k7JFScab0V2c7D4S8WeKNjeKdW+wWYxixsvlGPQ44/nXZaR4c0rQbZYdOso4dowXxl2+p61R03xlZ6xbtLa202+MkSI3HlkepqG88brDCYrezNzcOP3e3JH510SxWHox51qRDDVq75dkdQIXc4VGJPoKkW22nEhwf7i8tWVp/j7RbqzFnPqMUF8BsdC20hvarkccpiBeYOjc4TgH/GuDC5nWzC8aMeW3c6quBpYRc9V3LZuIYeI/vDsnzN+J6Cqxklw3l4g3dWXlz+NKq7RgDA9qCuRXqU8DFPmqPmZxzxjty01ZGffyLYaVd3CDLiMnceSfxrnpda02z/s6E3CeWFEjgnr/k1u+ILV7nw/fQRk73iYDHXpXipMeAZm+bHUnmninGEeXZG2Bg6r5m9j1HXWtb60i+zujMr54GDg1qaVaWuoWP8ApFvHIbaZthx0OBXK2ejWl1Y2+p21zmOQKWAc5B7itmTNnNKsRfO44KNtrxXi40n7SSutj25YD2q9nTdupJpFuqeLr1WASLKR46feWr7W32O/jnTI58tx6iuAufEF5ZeMJo3ucIxichhnODXaa/qtzb6stqsMcqzPG6MvGA2DVUMVT9s5L7VvvMK2Cqqmoy+zf7jfAIpHijkHzop+op/NLjivp3Z7nyt3HYwvE6tH4fkSOR0RpE3KDwfmrN+IlpFL4A0OIrJulnZN0Zw3K+vpWv4lGNFf/ron86f4osEvdA8LiUkRJd7m7Z4rycVGMKi5VY9XCylOGruedw6Xb6TMkKRhY42AVR0Hv9aTQNHW8+IBvAhAtWluGP8Aujj9a7jxNoUUkayW6YlaXOR6ZrR0bw9BFbX7RnZJdKULDqM15NajOnTavdtpfeenCuqs03ol+h45cx+agmuEy7knJ781TeKMfMhKsOhBrrPEWkiy8P2FwmTsd4Xz9eD+lcosZduK+7wTU6EfuPh8ZH2deWul7/eSw6rq1thYL+dMdMOa1tN8VeKftkNvDetcySuEVJEDZzWR5eyvQvh3oKmF9YmUFzlIR3A7t/SqrqEI3kTQcpytE7hGHkgPEpfABYEjmnxJExAlJT1I5puKXFeZbsenzW3HPDbBsfbYVPYSErn86RLbzP8AVz28h9FlX/GpY7pbaFi8auvcEZqO4Sz1H5fJVH7ECvgM34lxeV4qVBxTjuvQ97C5bRxVJTTaYpsbkDPlMR7c/wAqY0MqffjdfqDWe2hTxOfKYj6HFWklvrGD97ez5+6iK/U1hS435mlKle/ZmksjVrqQ/BoxT0ebZ+9laRzyWY0sZaMkqx565Of51+h05ylBSas30PnpRipNJkeMGlAqhrN1f6dYefZGJ9rfvBOu7j1HpXPf8Jxq0UuXt7Nh/dEfH515WNzing58lSLPZwWS1MZT9pTkrHYUYzXNQ+P9x/f6ds9fKK/1FOn8XWE7Bo9Sv7EjqBCjD+Vcq4ioPaLOr/Vyut5I6QilVC3QGq1jJNdaZG093LdLId6PIgjbB6cCrESeTu2EruGDyea96lUdWCna1zwK1JUqjhe9hdhHWqs2p2Fvnzr62jx13SqP60uoafDqOnTWkqjZKpGfQ9j+deNXTx2F9PZXVhGJYWKN9fWpqVHDc4MRVlStyq56y3iXREznVLc4/utms66+IOgWzlEmmuWHaGIn9TXlTBZmwiYHarMSC2X5B8x6mub6xN7HHLFyR6z4f8UWviOO4NrZ3UJgYAtOAFbPpg5rbV324JUe4X/Gub8EWhg8OJM4+e5cyH6dB/KukArsgnZXPTpTcoJsaUBbLl2zwfmI4/Cs28i0GzuiXsSZCMhpCWz+dawFUtX0pdTsGjHyzL80be/p9DXk5tgFiqV4fEtj3Mqx31aryz+FnHag8NxdstlF5atxtTvVm10CTy/MkGD2FXtA0l4d01xGVcHAB7V0AEcikd/SvzazUrM/QOZWuir4fhaGzl3Lgl8fkK1s1HFH5Vuq+2fzp4r9Sy6HJhYLyPzfMZ8+Km/MdnFCFfNYbhuYA4ptNUbpm46KK7WcKZl6an/Fxp+P4U/9BracZupTjsP61laRn/hPpyRn5V/9BrZcYuJOmDXHR+OR11vgieJ+KtM+w6xcbf8AVtIxHtzWTaz+S+a9T8VeH11GK4aJf32Nw9zivKks7mW/S0jiZp3bYqDqTX09KqpRufKVaLjJxZ0Gj2N14o1JbJGZLZMNM47L/ia9Wt7aK1gjggQJFGoVVHYCqPhzQY9A0hLZcNM3zTP/AHm/wFawjJ6CvMxFb2kvI9bC4f2MfMZimXED3NrJBHcy2rOMCWNirL75FWPJYDODUZU4IrgxMPa0ZwXVM76cuSakZq2uv2BMo1mW6A7TAOCPoatp4lsHj23kCwyjg7YyRn8DWWb24khYMx4OOKbZ2UF7KUlba386/EaWZYzDN3qPTsfbToUqi+FG9b3Wl3a/ubhS56Kr8n8GxUaT2s7N9nkdwhKtujxg+nvUlvoOnpFtNujY53Ec0iQpAuyJAiDoBX33DOY43MOadSV4Lut2fP5lQoUElFe8xBtaLeGAGcc8HP0NIg8x9qYdvRTk1JisvxDaGbQrkxM0c0S+akiHayleeCK+zqTlCDktbHk0oRqTUHpc0TGy8FWB9xSYxXnsfjTVwIVurh7kw/dYyMpP1wefxrUj+JepJ8r21q6kYw6kn86+ehxFTlo42Po5cN1UrqSZ12KMVw0/i3XZ83FtLahVOTEIAf5810/h+61PU9MF3qHlQmT/AFaRxBfl9Tyetelhczp4qfJBM83F5TUwkOebRp4oC07y5NuBL/44KxfFerajoHh97+yht7kxOPMEwIwp4yNp7EivScranktJGzto215a/wAWdamVfK0zTIcdWLO278M8Uknxd1dc7dM07Pbhzj9a53ioIw9vT2ueqYoxXli/GDxBMoSPSdJjbu5jb+W6u78NJqGoaQmo6xMxubw+aIoiUjjT+EBR7c/jVU66qaJGkakZO0WbIU46GmNLGh+eRV+rAU5bSBCSEPzdcsTn9ayPE/h+21jRJYlgVZ4hviZRg5Hb8aqpOUYOUVdo6KUIymoydkX21GwSYRPfWyyHoplGaq3fiPTLQHMjzEcYiTdmvI1t40zt3FuhLdakCv0yRXy887rXsopH1MMkpJXcmzt7r4jQxymG10a8mftuIUVteHNS1PW9Pa7uIIbJTIVRBlyQO+enWvNUV0QsDzivWtCszp+hWluwO5YwW+p5P867cuxVfE1G5vRHFmOFo4amlBasmNkXYGS5mYf3VIQfpXDfE3wgb7TBqtgr+fariVAxO6P1+o/lXoeSO2aXDuCG27SMEYzmvfUrO54DjdWPmSHSJH+Yxnb9KjlUISigACu1+IdldaFrRgVj9juF8yEgYA9V/CuKILc16UbNXieS+dN84+1tjPcRQjlpXCD8Tivadb+G+kamLRUhWPypo2lGcBo1XaVAHTPBrzTwPp/9oeNdNiK5RJPNb6KM/wA8V79jJzXFioxlaLR3YW6TkcTq3w10m/t9Fs4LZYrXTp/MfgZkTqVJ75OKpax4Xj0e4P8AZbLBp9uPtMkBQZd3JUnd147CvRRWJ4xKr4YuWx8wA/LIrjnThZux2wbTWpj+BUabxHcle1qP/QhXeR2KRM5SNUMjbmwMZPrXH/CsCXX9Qdhx9jUjP+9XoMm1c5rlpTdrHXUgr3KDWoPSo/s+DVl5QDgVE0ua6U2znaSM/VYEOmTM0AnMamRYyMhmAyOPrXkHhjwJqWveE57vU5Zh9suZbpIQdoLbCA59ecY9vrXtLtvyDyDxTI1WNFRAFRRgAdAKmpRVT4hKXLsec+EfA0OsfCZNL1KJoJnnllRiPmjbdgH9K7Twr4fTwz4btdMVlYxAl3UY3MTkmtYHaMDAFLupQoxhsgcm9xcZrz74q+FrbXtLFxbSx/2pYIXEAYbpY+pGOvHWuk8X61e6NoMkumWj3N7IdkQAyE4yWPsBXzlb30cmoXmoXt9dnUlIeGRH2lmJ+bLduOwrmxNeMPca3NaUXfmRX8PSWtzr+2dZIMOJIpUbaUcHIOa6T4p+LtV1LVbSwu5IpYbOHCvF/wAtnb7zn34Arjrk2sN7H9mnkm3xh3LJt2t3Uev1qC6le81BRJIxi24A/u15dr3V9D09HG56bBdaDp11o8trq80l3FaG4u70IHVH2fLGgP8AEOmegrCvp9O1zxML62jvLLTFlVp7hyrygnnPHGeOlcXDKI4zbJKzOrEAZ7V6f4P8P6lqvhzVLSWAtBFbPLDGV2kzEfLz1PAzisnGUnyQRzu0dzpde1GTUfh/p+oWS3V1qbXnl2d60zJLxyWC5weOOOKnt/ipHZ6fJouu2ynV1JikuTjyW46SbeT6Hisz4WeJb7VtVTQtZRLtLOJpLYyxjfARgEdPes3U/hfrV9fXN+m0m5vpA0Z4KIW4f3GK7Ixq8inTu3szLminaRxPi34d65pSHVZbFY7GWT78bhlUHkdO3pXItbCaMon3lOOa+utW0qO88I3ejhdyNbGFM+oXg/pXylLaNZXcik5YNhvY1vWo+ztY0pVOdanpHwN8JRX+s3Oq3Uh/4l20RIjFT5jZ+bI9AD+dexazHLZ6loc4u5Wt/wC0FEqytuAJRwCCenNecfAq4Ed/q1pnBkgjlx9GI/qK9C8fWEOqeEWsprh7cXFzDGssYyyEuACPeuqhpTujlqazsxvjnwfpvijTJ9U1maaKOygdoRG2NoxnJ9SaK4n4vapfeHfDNroX9t3F418My+aqhvKXAA4A6miuOtKHNrHU2hBtblH4dalbaPpt3cX8giitiQzHsc16BPo9x4o+G1vbfJK8sgmUtwGTfuAz24rxC4hmk8LN5UxZJ5iHUL1I5Brb8L+NvEXhCCC7ltvN0ZsLNaxKSYlXjeCemTWNFxlJxlsb1b8uhW8V+EV8E3NhdzvFc3LSl3tWXdEV7D39688vwt3rss0caop5CqMAZ7CvofxQun/Ezwpb6ho1zCwtZd8pl+Vo1x82RXz9bfvbmeaMfK0h2/TPFKpS9lK8djOjLm3J9GsrVL1f7SuGt7aRsSSKu4qvsO9dRrOoXMpdNH8SXOo27x7ZIUDJtjAxyvTGK5iUNIpz2p2nWF5NqdvbRBopbhljUsSoO7gZ9qx9q2uVF1Lbm14S8QT6BqYZJG+zyHEsYwdw9s8Zr2bQ/Eljf6QZV01oJYwWRWUIJSOu1uma8D1uxuNF1WfTp0H2qJtjBTkA/WruleIdV02JoY7qTymUh4mOVYHqMGtKGJnh9JbGM6Kqao9t0bx9Y61rUmmwweTKi5AnkC7yOqj1NbMf9n6za3UBhClv3dxEy4YH3/oa+bpr23+xKsNt5V2sm/7Qshzt7DHYj1rcTxh4guvsc873BlhZZJJwSpkhHAHHBHXn1rtpZgnG1Uwlh2n7p7hY+FdJ06xjtbWzQLE3mJu5Ib1zXMeLvGTeC721sLYRXk9yS7iRslPXp+lcNrvje4TULhbHxFfvYhN0QCgNuP8ACT1xWPL4d8QatbSa1qlvJa2UaLLJcTfK8iE4+TPU1c8XdONJfMqGH+1UZp+JfiPfapqDrYxx2cjJ5W6MZfb7t2rqPhx4G0240aHWppriTUHckSD5fKI7L6/Wszwm+laFqDz21rDd6LfBY5PtJVpkPTkV6V4f0J9A1m4htH8zR70edCo5ET9x+NZ4eTlUUpa/oXVty8sdCja+CVtfFK6u17NMShVhwpJ7E461tarKtssNrBIq3Eg+U4+6PWtpkVFLHoBmuKtIhqepG/mdm86YqAD91BXoVp+zpvkOelDnmuYyNdubS0iOlWWEMjb7iQcGRqktriPQ/B99qMiAzOn2e1JH8R7itDX/AAKms26SQyG3mE2/eP7tZ3iDTZdY1W20SAvFaWMYbeBwzZGa8CrBtxox3lr8j2oTXvVJbROGtdFaSa4kiiWWZlCnf3PrmvUvAsrJZjRrydDcRfNG27IK+mazL7QJNE0qZw+4vcKA2OxIFJd6dJpo324CTR8hh3FdkcM6M/aQ3RhLEqrT9nLZncvGUcqwwRxTCPSqWk6vLeyC3vGUTMgaN/8AnoP8a0mXnmvbpVVUXmeLVpOm7dCq4zkEZBrwP4i6BcaH4hdow32O5JeI9ge619BMo+tZ2saHZa5YNaX0IkjPIPdT6ioxNBV4W6m2DxH1epzPbqeK+BvE8mj74JkM1nIfnT+6fUV6Ut7b38X2i3fersT9K5e9+GeqWEj/ANmSw3FuTna/ytisTTtF8TvELjTrW48pmK5jcYyDg8Zr5evg6z9xo+vo4+hf2iY3xxDMmvmVAAphVifoa9O0q3/tyw0LVFwUih2SEHuvSuXi8D6tqMKy67cMCQEEYG5sZ9a7/wAN6fDplpc6ZbxhIrfY6AnJwcg/rXZQwM6TpzqbI8/F5hCvzRo72ZeIyaUDilIx2pbflG88YJ+7tNfS3PlbGP4nX/iQyEf89E/nUfjghPBujxSu0aNv5HUEJkVJ4oJGhvxxvT/0IVm+Op93g3Qy5J3SSgZ/3K8nG/Gj0sG7RZ53rGr3VrdWBsL+8WOSPLbmOM+2etejaXqt3pfgmwuZLlTdykzOZv4lHb9a8fsLgT2thbTSFpzM0QjP8Poa9J8dr9nGnWUfS3tgDj1IrKbhWqUaUe7b+RajOjGrVl2Vvmc7qPi19U0uXTRGrQvOZA54KnPasaNQpNV4bYrpqyqhLmU8j0FWHYYDKeCM19fhIxhFxR8lipTnK8jQ0nSpNa1aGzjBwxy7D+FR1NewwWkdvbxRQL5SwqFTHYDtWF4H0ZtH0Zb64h3TXY3Px8yJ2H9a6sbJEDxkMp6EV52KrwqzdNnpYTDzo01UXUrqd+FYBZPTs30pwSnvGHXDDIpoYx4EvK9pPT61x80qe+q/I7uWNXbR/mNePdGy+oxVGEsrAqcEGtMqR1rJuWEF4yYIz8wr4TjPCe0pwxUemj/Q9nJqvK5Upepv204mgy2Aw61DcRruDkA/3a5uTUp7WUbc7SemK3Y8mJc5BIyR7181wvlDxONVWXww1+fQ9HM8T7Ki4rd6CEZNKFpQOKUDiv2k+LsRTQpNC8UgyjqVI9q80vbN7W8lt36xtj616jjiuZ8V6XuaO9jHJ+R/6Gvm+IMJ7agqsd4/kfT8PYv2NZ0ZPSX5nGY281PYWqahqEFtt5kcA/Tv+lEkTKeV4rovBunpJey3hXiJdi/U/wD1v518dl+HdfEwp+Z9jj8QqGHnU8jrQiqAqjCqMAe1AFSbfSgKR2r9TVkrI/KXdu7GbfauB+I/h0SCPWIEwwxHPjuOzf0r0MLTLm1iu7WS3mUNHKpVgfQ1FSKmrMzq0+eLR4Za2wRdxHNBheS4WNRlmO0fU1panZ3Ol6lPZSR8xNgH+8vY/lVrwtZtf+J7RHX5UbzW+i8/zxXIoK9j5uKk6nK9z0+0tVtLKC2XpFGqfkKmC1JtyaMV3XsfTqNlZCAYFKDg0uOKTFK5RT1OK4kQPbEZH3l9R61hT/bLdjIrncPStnVNd0zRYzJqF7FBxkKTlj9B1rkNQ+I+gQwJchJXSUFo1GMsASOR25HevkM3yxTqqrQ3e6/U+tyrMuWk6dbpszvI93kR7zlgoB+uKePSvMn+Ld8ZoPL8Mb0njEi4uhnH5Veg+LWmqiS6jpN/aQu5QSR7ZgMdeBzX00KkKcEn0PmpwlUm2up6ABSouHY+uKzdD1/SfEisdH1GC7ZesQO2Uf8AADg/lWoOvPUetaxnGavFmUoSg7SRi6KT/wALHvCSQNq8f8BrbdyZ2B9KytGiX/hO72TvsUf+O1sSx7XZs57fSuah8cjprfBEwNX1eDTdYghuG2rcRnafcHpVjS/DVpb6nJq5j/fyDCAj7oPU/U1m+Ibvw9aaxY3utXqBrIMyW6je7McYOB6Yrl9Q+Nlwlw8en+H1uIwfldrjqO3AHX2rpqYmEEoxevU5aeFnJuc1p0PVxEp7VMkIHavFofjbrjyhW8N26JnljK3A/KuzHxJgsrOO5vjpriTGI7e8y4J7EFa5pVUldnTGF3ZNHctFkYIqs9uoPWszS/G2i6v5Ua3DWdxL9yG6Gwt/ut0P51rsGDEMCD70UqsamsXcqpCUPiRkmwijmkBxgkmqF/phQedbsQw5xV3VIpEu0kViFdcflU1hBJM29zmNevvX41jMvqvNJ4alu5fgz6yjXisMqkuwmmS3TaaouRtZucd8dqsbc1OVOaAnrX7DgMJTwWHjQprb8z5GvUlWqOciEIKSSASxshGVYEEfWrATFBrsbvoZJWdzxm+sGtbyaA8GJyv5VRkRlPIrt/FujTya8biCMsk6Bjj+8OD/AErNj8NXc4w6hR71+X4yk6FeUOzP1PB11Woxqd0ZGiWMmq6tDaRsVVzl2H8Kjqa9bSNIo0ijXaiAKo9BWF4U8NnRreaebBnnOB7IOn59a6DBBr7bJcL7Chzy3kfD55i/b1+SO0RMVXv7GPUdOuLOXlJ42jP4irVGMV7h4LVz52m0p7S6ltpsiSFijD3BprWyqOldx8RNKNrr63iLiO7Xdn/aHB/pXJGM9zXnyp2Z85WcoTcWP0DSX1bXbWxQHErjcR2Uck/lXvyRrGqoowqgKAOwHSuB+FujbTd6rIvX9xEf1Y/yFej+VmuilHkR7OCp+5zdyDaO1IVPpVjyMU0oR2rW53WPLvGOjDS9YNxGmILo719m7j+tYEYB5r13xBo6a1o8lsQBKvzxN6MP8eleVGIxsUZdrKcEHsa+QzLDeyq862Z9jlmK9tS5Xuizo9uL3XLO2xkPIMj2HJ/QV62cE1wXgLTvO1ee7I4gjwPq3/1hXoPlZr2Mpp8lFyfU8fN6nPWUOxFTgKeUxSAEV69zxTnfGfhlPEvh+W2UD7VF+8gb/aHb8eleBNE0UjRupV0JVlPUEdq+oOleP/FTwz9i1BdbtUxBdHbMAOFk9fx/nXZhqlnys48TTuuZD/hDYiTVr++I4hiEan3Y8/oK9XzXDfCmz+z+EpLkjm6nY59l4/xruM1nWd5s0oq0EKOaxvGP/Ip3n0X/ANCFbQrC8ayeX4QvG9do/UVzT+FnVD4kZPw5naHVbwg/etkH/j1d09wWPWvPPAEgbUrkjp9nX/0Ku7BrDDxXJc1ryfPYlLk03eBTM0ma6UjnbJCeOKQHmmZozxTC5LuwKiuLu3tIGnup44Il6vI2AKK8v+Jt9qNtrGn29gTPqExMkK7dy26L/EFPG4/3j0HSsqs/Zx5iopydjS+JF6uv6TDpml6gigA3V05YqqQrxubuRz074rwW4EYuJIo5BJEGwHxjcPWvTfD/AIU1Hxx4M1PVL+8nm1KZwlrLK55VOq/QnP5Unws8IWs2r6rHrmmiWS2CFFnU/KcnPHftXk1qcsRKLta50wkoJnA6ZZTxapZNLppuob3KQo4wJcnblT6g96s+IfCWseGZEGpafJEjnCyZ3L9Nw719A654S03XdJisxELR7Xm1lhG0wt149s9qj0KzvdR8LzaV4nhW6eORoGZl4lQdGH59a2hgrNxfyZUcU46nzBEpstUhuUCsYpFkAbkEg5wa+qfCfiLT/Emiw3tg6K7KDNCD80T9wfyr568eeE5fCfiOSzyXtZf3lvIf4l9PqOldF8HfEraN4hOlz7fs+pELuPVZB93n36flRQbpVOSRpXiqkeeJ7ZDoOm22uSavBbJFeSxmN3XjcM5yR61oZpMnPNA5Neqklsea3cVSMjNfLfjO2Nh401O32kLHO3Pbrn+tfUbV85/Fm2EXxA1AjIEm1+nqorjxi9y514V+80bfwXjlg8XJPKfluoJUX04wcfpXsHjKeS08F6jdRGIS2yrOnmfd3KwI/lXhXwgmu4PG9ipkDWnm7SGPILArx+ddP8eNckGsaf4fti7eWnmyKrfedjhQR36frXPSqqNJmtSF6iOF1q91z4meMHkS3aefaFEcIOyJR0Gew9zRXv8A8P8AwXD4Q8KxWhUNfXAEt3LjlnI+79B0FFEcKpK83qJ1rO0UeQ+BLrVbu8j021NiiyZYfaB8ox/WuvHhzXtd8P3ulavdRNZyxkWlzbHYqyK5+VwOoyO9eZaKxtmuZ2+VY1G3B5JNbNnruv8AhOSCWCaSGK7TzVgl+aORc8nFeXRxapyamnbuddWDa0ZX1W1bwT4TnsZ4L3T9Zu3MHmxyfup4v4gR0PB4PvWHoemfbr2CztlJeZwij3NW/HHiuTxh4htZXh8lbaARmNWyu7OSR+n5V0nwmthdeJ0mkiaNLZGcF1wCx4H9a7ElVmox2MleEHJ7m9qnwejeKyXTbvZIoxdNKch/90du9dI3gqyk8Z2+pvCpgtbVURf9sHg/gK6wkLjcQv1NNYjNetHDUou6iebKpJ7s858S/DVdd8RalqKyNCXjV48YO+TGCD6DgV5fqXhrWNL1AWk1lMZiSFVBu3euMdRX0bdXMNpC008ixooySTXknjD4j3C6uP7BaFHeLyjPs3yjnoPQ1wYvDUd72bOmhKo9tjz59Dup7B9QLJFChwNxxuPcCrUGqz3QtrE3jT+TF5MQPG0E52D8aluvCGuDSZ9Z1ZZLKxjG8NL96RmPAC9smsFIV+yxSiTneVKgcgYznNebKm4LlZ2KUehv6zo154T1OBNZ0/Ib5jEW4dT3DCtBNTu/ElxZ6Nf6zKumMw8s3D7kQDoDjrjpUGsahJdeCNNstQFxc3yu0kE0ufkh6bQf4gf0xXPCafyEgDnYpGxfQ+1TP3HZMSfPuep+HNK8OL4kuINPuRcRC3Ksk6EGVh94xn2616D4Kea3sWT7Wl/pznNvcoenqrDsa8BWcPexOZXt5Y24YNgg9zkV3PhW+1uC3uYtFt59Q0aPc08LMMHI+bB6+/Fa4fEQ51eNmuxlUpu257FfzxS6RcyQSLIBG2GQg849q8N1LxfqNy4hsIzYwCMKxX7ze5Pan+G/HLeFLK/02KBrqS4Z9qs37qLPQjPOR6VgbL25VS5LbjtJUYBrprYyM0lE2wlNJuUj0vwnrNxJYS3kk0xtrSEFgTkO3pU1rrd7AqzRrHKZy25ZV2lSeetcR4f1m506+jsUn8u3lfaysMrmu7ubcrHCHw37wjI+lcGHmozdVbnpVOWvDktYj1vxY11pa289gySmZTlHDKRmql34z025vfKSXYGwGeZcAe1RanbIsSMBgg4qKbR7O9ssyxLnb97Fdc8Ze0+4qOWp3p32Op0kW+reHIpIZNxiZlSVOoIPBFben35vUeCdVjvYAN6g/fX+8Ky/Bml/2Z4Vt4QCNxMmD7mrWp2krlLmxbZfQHdEw7+qn2NevyvkVWO6X3ngzcVUlSltf7jRI9KTB7kD61HaXUeq2f2mDMLKdk8TctG46j6elSeUqnPLH1NdNOqqkeaJyVKbpy5ZCFiH2qob37Vh+HPPsrjVbM24VFuTJH83UNz/ADzW6zKo+ZsVzF7q6aX4oeG2imu7++jBihkG2JQv8W7+lceJrRpyi99eh1UKUpRktlY6Xyp5Q0kkgjCjPHQfU1j6ZqsZ8SxRxv5ourcq+OgIPHNSpDNcJv1Tz5mIz5SriMfgOv41Dczwh1aNGQ27R4GwrgZ5qMRGrUpuT922vnoaYd06dRJa30NwqrctuGO2M05Qh6SLn3OKfO0fnEo6jd8wOeOaiLM3DMhHsM12wcnFNM45qKbTRl+K4iPD0hI4Mic/8CFWr7RLfV/Bdla3MXmIY5GBHVWHQiszxjGyaCpU8GeMHHHeuhSaaDw7pqxtz5UhI25zxXDiHJ1F1Z10VHkfY8m034cajea3pet/aEayJWR4jwUA/nTPFGkeKNW8Z3U1rp0zW7MFjbcAu0DGa7vw1LrlzLaRXKW6WKW5bCD5j6ZrctJzKTHMhinXqh7j1B7iuSjRjUxDlquVW+Z0Vaso0rb3Zw3hz4dSQKJdYmPJ3fZ4zx+JqNPBcc/xGliWEJpkIS4KgfLyOE/MGvSMZ4pIVAQsByeCfXFe9TqOmnZnjVaaqtXWwoUAY7VVktnikMtuQCfvIfut/wDX96u4ppzWMoqaszeMnDVEEZEyEqpBX7ynqtVpdW0m1inkvLsJHEPmKjdk+n1rF8T3iWtwZZ5ylnDGTLHE2GkPZSewrAsraTXGlvL0C30+1TfheEQf3R6k14lXMZxvCPTqevTwEHacuvQ2LP4h2DXih7RrbSZQRHLKw3Fh147CujuooZUWcKGBHyt7GvJbiVdce+eSFY0MXlwoBwi9sV6N4dE8Onppd3N5zLGPKk/vDHT6ivLr4WpWw9WFR351ouz6HXKUIzjKG6/FFyC0jkl3lRhDkfWrmOaIYjFGFPXqakxXq8PZd9QwcYy+KWrPGzDEe3rtrZbEYGKXFPxRivobnn2GgGmT2yXVu8Mn3XGPofWpQKcBis5xU4uL2ZdOTpyU47o5ObTI9zRuMMpxW9pWnrp1gsKjBJLMfc0+fSUuL1bjcwGQWHY4q4etfP5VgHh61Scltoj6TN8wWIo04Qe+rGbaMGlBp2BX0Z8yIBS4prukUZeR1RF5LMcAfjXOal4+0HTY3b7Q90U6iBC369KxqVoU/jdi405z+FXH+L9NE2mPfQxK89uMtxyV7/lWZ4AtxcJdagy458lM/mf6VmRfFk6jei2stHHlyME3Tzdjx0A/rVLS/iBe6XAbO28MNJCshYlJWzkn6dK5XjKKd7mUcoqTxCqRR6ntoxXF2fxN01zt1CyuLI5xkEOB/I11+mX9lrdsZ9Lu4rxF4YRn5lPoV6itoYqlU0jI76mBr0leUdB0jrFGXdgqKMlicACvK/FHxKvr+aWx8KwvJGj+VJeAcbvRT2+tX/iB4hbU55vDdi7Iq/LcSg457geuP51zWlabFpNp9nty3lhs5PUn1NEObET5YfCt2TWccFTU56zey8iAeHjLKJ9Uu5rqQqMqWyM98nvUtxp9r5IUW8eEGFBGcVpMcioXUlcV6tPDU6eyPm6+Mq1d2QW9uixgKgX2AxUjWilc4/KrEafJxU6KGHA3HpgVrKMWrNGEZSTumczHoVtZw7oS8RSUyeahxKp/2W7V2nh74iXmnR2th4g8/UG8pmebYBLGAeDu6OMevNYOoTCFoY5SFBcdeMkmtSK3s/EN9dxGQ28SOysdhBx7HvXjV8NTjK8Xys+gwuMqyjaS5kdXYeKtAg8STXg1i0a2uI1kjkMgAxjGDnoR6GsHxR8Rb3ULWdPDi+Xa7tguz9+X1EYPb/arM1vwDpeoXtvLK000ixiHG0BWPZjjHNdJB4JeWdnuisMSELCkQ6LivPUnzOEna/U9Z2cVKKvboefWVq80ivqTMkiREERk7pG7M7Hqe3HpVqC3hgBEUSqOvArrtW8INZw77aVp2J4UjkCuX2sHK4wQele3gqFCMfc1Pm8xxOJlO1R2X4CqeetPmghkjIdVfPtmlSIA5PWrRXbATgdK75RTVjzKcpJ3MGezErQC3DxrGAzRTHcu4HqB2B9BXXeH/iDrGmbLDUYH1GMgCNUHzRgejHrkZ4PpXPW8gkuWBI4Ufzq/JDHt3DKsOQwPQ15E8up/FT0Z7tLNKkdKnvRPSdQni1/Qre80qXzlaUICOCpPUMOxFa1hamxsY7cuXZRlmPc968N0PxVP4A15ZpPn0u7P+kJuJK88YHt2/Kvb7vXNMs7OO7uL2KOCVQ8bZyXBGQQBya8ilhqdPEzxNVWnaz/rzPYnNzpRhS1i9S1k5oJzXDXvxY0aKYxWkTzt0DOdoJ+gyaoN481+7aT7JZxwlVDL5lsxVuemc1vPMKEOpUMvrzV7WPRiabXn2ofESe1spGtbmwvLlOfIW3kVhjqMk461NH8Tobe5tra8gs53uGwJLS52rGMZO4OOD+NaRxlNmcsFVXQ6bxFNJbaV9pjAzCwLcdjx/hWXoGsyajqKW5hVlwWY+gFaFtrei+JbN7SG6CNcoVWKYeW7Z7gHr+GaTwtov9k2Mjyri4mbBz1CjgD+teTisDHFYyFSOsXv8j1sLjnh8FOEviW3zNx2DMeOKiIzUhHNJjmvo1orI+cbbd2N2e9KFFLjmlC07iMHxlow1bw1MqLme3/fR+vHUfiK8hjtmnkSOPJdyFUepPSvfwOMHkVwGk+FmtviNIhX/RbUfakyOoP3R+Bz+VYyVzysbhnOcZR66M7TRNLTRtFtbFOsKAMfVjyT+daI4pM0uaD14JRSSHZ4ppopCRihFiY9q878d6T9iv11CFcRXJw4H8L/AP169FA5qnq+mxatpc9nKOJF+U/3W7H865sXQVem4deh1YTEPD1VLp1MTwDbGLw6bhhg3Epb8BwP5GunxVXSrT+z9HtbTjMMYU49e/61ZZuK0oU/Z04w7GWIqe1qyn3FOO9MJHakJzTTW6Rz3FJzVLVdOt9X0q4sLld0U6FT7HsR7g1bycU0gmrWmxEtUZHhzSjovhyz05iGeBMMw7nJJNamKXB64pMH0qm76iStoAFc747BfwpdL2UBj/30BXRgH0Nc/wCNX8rwvcl0LCV1QAe2T/Ssqj91mkPiRhfD1QL25I/590/nXd5rg/huJZZb2Zlwphj2jGMA54ruuhqMN/DRdf42LSUtFdBiGKWgUtIYVTk0u1l1Br14g1wYTAGI6KTk4q3TgM0NXAztF0tdH0e309MFLddgI7jPWruxQxYKAx4JxyakxRSVlogsMC4pSMin4pdvtTCxx/xD8LJ4l8MuFUG7tMywnHJ45X8a+e41e2uFcZR42yD0IIr60EZz0rwL4t+E30jxB9rt1aOzvsuCo4Vv4h/WuDF07++jtw0/sM9d8I66viTwzbXpZPPxsmVWBIYccjtnrW3XzV4C8azeDNYe2ghFzDehUZHfaN+cK2e2M8+1fSsaPsUuBuIGdvTPtXRQqqpHzOatTcJBivDPjdamHxRBPt4mt15+hIr3XBrxX4+Ov23R0QlpSrKygdBnilidabLw+kzivDupppUMzCdLeeFlubdyM5kUghceh6V0Xw/hu/iF8WhrGqKHMTG8nGPlG3ARQPTOPyry5GcXak8qvHJr6S+DvhCztfDdp4idJFv7hnKMHIBi+6AR0I4zXl0YOUrdDuqySjc9RjGWyaKbvVepAor0mmcSaPlzw7pV14kvobK2aON5ACxI+5t7163q/gvSZNCsJdTld10aN3kIOBIMZIPtmvNEllt7E61pPnW13AwDlF6g9c1reJfHGpX3w6YSmOL7Y32cnGWk7kj0GK8jDSpxbjJXO6spStY8xtYPMu3mXhWYtj0Br6F8F6XLaeErRpnzNMgc5HQfwivBrT9yqs4yhI3Y64r6N07VdOm8OwahDcIliIgBI/ygAcd67sCo8zkc+LbUVFENzo8N3fx3QllS5RgdruWT8B0qr4w8caV4StP35W4vXH7u3jPJ9z6CuG8ZfFZ2DWXh8bDnabplyT/uD+tZHh74Z614inXUtZdoIZDvPnEmWX/Cuuda75aSuznjSsuapoiC0l8WfEbW32XDLAD8zciGFfQep/WvUPCfw80jwwPOCi9vT96eUZwf9kdq3NNtrHS7COztrZbOKMYCKMD6571fUKwyCD9KqnQUXzS1Yp1nL3Y6Ig1HS7TV7F7O9hWaByCyN0ODkVzt18ONEm0iHT44BFFFc/acqOTk8r9McV1gB7c04e4rVwjLdGSbWxyfinwJZeJLaEBjby20Zjh2/dH1H4VwnjX4b2+heDILmzVrm5tpi9xN0JjPt6A4r2fFMuLWO7tpIJlDxyqUZT3BrGrhqdRN21fUqM5RPmi38J6veaMdZW1f7GpwGz1GcE49KvWet614SvJoreeeymB24jPyfXb0NfQ8VhbwWS2cUKJbqmwIBwBjGK4rxd8PV1qd7q3l2XHkpFCnRcjqT+FeXXwDpwUqb1OqnXc5WaPG7iWa4v5Lh51uWkBmkZFwRk859K6rwv4pstLsbu1uLGK6M8bbWlP3GxgYrqrjwxZ+DfCU6Jb/AG/WtRQRYA3Yxy20emKzNL+FjN4akv77f9rkCSQxJx5YzyD68VxfVKjnaO9tTojWUVzHC3UqopuLaYBS3MEgO9D7eorqbHxtMbOKFlM6Q4J3/Kw/GqvirQ7pPENzaeRHt06FrhWIx50YIPPqeaqy39hfadepFpDW00qq9sY2LBSv3x7g1y+zlF66M3hX1ujbk8ZQXQC/ZpyCwHyru59K7PS9Fu9Q07zXie1UjKLKuC31HYVn2N9cJb6DavFFHb6hCv2e4t0ClJAOjDofrXVaLf3pmn0/VHY3kRyCfuuvqtelhqClNQqrQqeYVIxbpvUu6dcm+tmQr5MkB2SxDqp/wqeRlhjJA+gHc1m6lFd29/b6hYIjSIds0Z481PT6jtVG91641S7eLQ41CRHZLcMNwhfuMdyK9VV5UpeyqK76eZ5kqSqr2kH6+QzVdWTwzqMd80oBmwtxAOfMX19iPWujgdNRs47yzkV7aYZWRTn8KydJ0G3jhae4Y3ksxy0snzFh/hVmDb4VlcQxbtKl+aSFR/q/9tf6iuV0qkZus9IvdL8zp56biqS+JbNmglqqNuJLN6msLxHCsOr6PqO0ZjnMTH2YYrpiqvGk0TiSGUbkcdCKx/E8Ak0CZx96ArMP+AnNds1F0rw9Tji5e1tP0LwTB2/l9KoJE0xuF+8JAxOfyFX5JAbIToc/JvB/Co7OPbGrsPn2gGulPnj6nP8ADL0JLfbc6VayyRruKbTnB6cVn62U0/Q7y9ht0klgiZ1Q8BiOgNXdNG21uoOAYZyR6kMM5qr4i58N6gCMj7O/8q58O/3VuxvXSdX1PNdT8WGW0tTrbw6cyuSbSGQuSR0Yg9quW/xheS0EEVhZtDboYhK8xQtnvivPPECI+pRu2WYxDluTVXCFEURoNoxkDk/WvDqYmXPc+ww2U03SV+p6HbfGMWgRY7C33yIYSvmn5dv4d6e/xbmkYB7K0AHKt5pyK5TwzpmnX1xePqNwlrb29uX81hkKxIVc+2TWbOsQdlUI4UkBlHBx3HtUPFTp6rqaQyyhKThLVo9CPxjn7WNmcekjVLbfFq8lnggj022kluHwqKzfn9K84iwr/KAAevFddoMSTyeayL5kS4Vsc810YatVrzUFKxx5hgqGGoyqcqujrtZ+IMmm2QN1NZ2bNxvUls/7oPNchN8U7d8g6xct/uxEV5vq9xdeIPFbxZ3SSz+TEpPCjOAK7OP4RYUeZrGGxzth4z+denisxwuAtGvK1z5mjgqmIXMiQeOtEWGeLzZmS4O6UNBu3n3yall+JOnvZfYzc3Jts58ryAFz9M1F/wAKhi/6DL/9+B/jSj4QQHrrMv4QD/GvOef5X1kvuOtZZifP7xbbx1obN5e4pu+XMsOF/MdK9F0q/k1O1DWsISeBRKoRtysB3B9K8h8VfDtfD2j/ANowX7XKK6pIjx7SM9CMH1re+FWr3NpEzNmSOzmGFzglGBDLn869OhXoY+k50NUcdejUwslKTeh7XYX1pqsQazuIppAP3kaOGZD3BHarbWswGTGwH0rwmHX9F8E387WMgt7tydzRfvJgD2LdqnPxcV/9ZqOot/vKD/WtacayilK1zGpKm5XgnY9pcrG2HdVPuwFRfa7Un/j6gz/10X/GvKrDxLpXiNiC0Vy+OcII5l98dGFXW0O4iZWElm8EozHItv8AeHoeeCO4rycwzGvgFzzppx73/wCAdmFw1LEvljJp9mj0oXFuf+W8X/fYpTc26jJuIQPeQV5yNDnI/wBdbf8AgMP8ahm8OGQBZJYTk9rcf415C4oT15Px/wCAeh/Y3949NW6hIIS4iI9pBTWuYF+9PEPq4FeYDwyoGAIT/wBsf/r1Rm8GNNcmRbiGPIxt8nK/zp0+KISesbBLJ3bSVz1o3trnH2qDP/XRf8axfEfjPTvD9qMOt1dPwkMbZ/FiOgrzE+CJluyr3ULIBkZhx/WrNv4MuotTtokv4lguXxMBFtwMHp/Kur/WClV9yLSbMv7LdP3papGxE2qeMD9ru53SAN+7QLiMD2Hf6mtGPwxYIQZEM56fvDx+XSunSG00/TgCyLFEuM9q4XxH4wttMQvPO0KNxHFGMyP/AIVxrLK+Nqc3Np3OmeNpYaCjy69jpoNNgt1/dQJEo/uoBUnl88dK8jT4nKk+VtbpV/vefz+Vdz4a8cWWsJtLmYAfMCAsqe+P4hVV+HKtOLlRnzPtsRTzaLdqsOVdzSu9KWbUopmjheERsro0YO4nGKxn8JrY3jXuk3M1ncsdw2udhP0Fdq0ERjSSNxJG4yrKeorD1vVYdLgZmdECjLO/RK8fCUsVWr+xho1vfp6np18TTpUvaN6fmYzWV3dsZ7u0VJo8pvX5i+TncT3zVPymErRsjhl/2TXO3/xKtVnPkwXF3/ts/lg/QVHB8UIw436fNGvcpNk/yr9NwsfYU1B6nwmLpTxNR1DqfLyvFQuvNXdH1/Tdfti8LiTH3srtkjPuO4qCdQs7R9wea76clI8atSdJ6iRAhanWJWwwJQqc7lODSRLuUgdRUj5WHGKJIIO2pUutPS8vvtE37xlcFM+xzmtiE+bdSSDCZYtgDGCTk1SiyZBipLaZkeQjmuecE3c6qdRxVi8121tdxZ5Bde/Tmuz1LVINM04zSDex4VQeWrzyaUzuQeiigzOYkSSRmC8AMc4rlqYNVJKR20se6cXHqdU/jCyAJFvKWHIU4rikhnvrmWVYSxZycKM4ya0AIoxvdAfTNchqnxBs9PuWi0+D7WRwzbtkf4Y6/Wt6cIUbuCMJ+2xdlLodO1hNGMvDIvuV4qCbKqVPcVyun/FFo7oG6sniQ9WgkJI/A9a7eO6sPEdkl5bTJlukijAPsw7Gto1bvUxq4SdNXRz0cbJOxCgY/WrxbzFAY7R6CpZ7rTtAha4u54l3cB5F3Z/3VrLf4kaQRtMlwwHHFuoqnUV9CIYWpNXGaxZxX1v9mEayPIQqKfUnitfR/CE7WaRalNIiooQQxvkhR2LdfwFYn/CwtFEgcC4DKcg+QuQfzqdvijYbtxmvCf8ArkP8a+fzXL541p0pKJ9HlmIlg4OE4tnc6foljpUHlWVnFAD1KryfqetWmhJ6151/wtKzz/rr3/v2P8aX/hadln/X33/fpf8AGvm3wvXk7yqp/eews3itqbJPFOnyWGsSyRkqtyu8EfqK5ieGRgVcdfWugf4k6TduouDO4XoZLdWArUgi0LxHbmW1eONv+ekAwoP+0nb8MV7EMrq06ajdNo7KOeUrqNWLSONl1G8GmLZGYmCNg6KRkqfY9RXoPhH4izxSw2l3M95bPhMSn9/C2Omf4gf8msKTwifMZZ7lAoPSEbyffPQUh8JaZKf3VzcpOo4bKPj8OKKOHxEfeiiMdisBUfLza+SPZU17SXjV/wC0rVQR0eUKR9QeRS/2/o3P/E1sjjr+/Xj9a8tHgq21m3SS41JZdSXhyq+SZV7ZB6t9KfF4AsbUMA82WGGDEH+YrmxecvBvlqwaZw0sBSrq9Odz1GPXdIlBKapZtjriZeP1p/8AbWlZx/aVpn/rsv8AjXmf/CLQiEwrKyRnqAqjP6VHN4ZjeMo9xMVP0H9K8/8A1kb2gb/2TH+Y9Q/tzSR/zFLP/v8Ar/jVc+KPDkczltZ09ZsBW/frnA6D9TXl9x4RsbkfvA24fxLgH+VVF8D2G8IJpxk+oOPzFaU+IoyaTjqzKWVW1ueuxeJ9BnAMWtWEmTj5Z1P9atnV9NQZe/t1+rivEFbTPAWnXEnnvO9xJlGdVMhx2T0Hqa5i5+JEskjGLT1GT96SUkmvqqcakleeh40rX/dq59OLqujPaSk6xaLNsJQeaOvas8+KtAKBv7ZsRxyPOXI9q+cbf4hzrIPOsUK558uQg/rXXWF9Y6/YedaSMADhhgBlPowqK9OtCLlR1fYuE4XSqqy7nr8Xi3w/JJsXWrIt1x5oq62s6UsIlOp2gQ9G80c14ouiQm4M91O0jL0SMYC/jVHW9esNFQIxLSEfLDGQTj1J7Cow6r1EpVI8oqs6UXy03zHsF/41sLecR2uy8UAM8gnSNVHtuPJq2PFOgtEjnWLJNwzhpRkfWvnFPHg84eZpq+Xnqsh3fyrpobHSPFMUV4sskYI27o8Kc+jD1rWtGdOLnB3t0FBpyUaitfqdF4i8c6pqvig6ZoOomGCMtteAD94BjnJ6+1ZN/wCIPFulKfN1K+nQnh1I3D2IxUuh+F7XRdU+2RyyyuF2rvI4B61uyfO2Cuc18Hi87lz3pvTqfU0MHBL3kcYfHuvlDt1O/wA+hYU7/hPNZKjfqGobsc4lFa+q+Fre9Uy24EFx14+6319K4u6tZrS4aGeMo69jXoYbHrEK8ZO/Y7FhKEuht3fjrWpWXyNS1SFQoB3TKST3NUz4z8S78DVr50/2pcH9KyiKMV1upNu92WsDRStYuXHirxFcTjbe3bSbck/amXgfjirsuoXN1ppsUk1W91Jo1lVmuGZOfXnA61kwN5bEEAqwwQR1q3HM8Kyqlw8LtGY3wMgr1AqlUkluYTwUb3SMVfEPifTJZYoLy4tn6NtnIzj6da9O+FF5q97rt22o3t1cJ9kDKJZCwDFhnFeZ3cfmHceoHFerfCmaCe+uVgiliWO1UESH7xLDJH4104Oo3NI4syw0adNySPTRS96AuaeFz2r3T5dDcUCpRETUi2/NTzIdmV8U5RVr7OvpQIgOlJzQ+VkOz2pPLyatLHxUqwioc7FKFyksR707Zj3q4YwKbsGMmlzlchWLKiFmICqMk+lc/wCOdDg8QeCruNo5JXRPOg8tdzbgOMD3qrqfjvR4ruW2lZmt0YI0ijgtnpXVaff2+pWS3NnIJISPlZelZRrQqXUXcfK4O7PjieJ0lZJI9kinaQwwR7V9NfC7XV8R+CLYyyb7yy/0efPU4Hyt+Ix+teZ/GvwyujeIE1eCMC3vvmbA4Eg6/n1rG+GfjaPwv4iWZpQdPu8Q3K5+6M8P+GfyzXJBujUsddRKpC59JvCAOK8e+PSgWmjhf9YWc4A9gM5r2SSVPJ83ePL27t2eMeteD/G3WbfUDpX2WaOWFBJlkOSDkDmumvNclmzCivfPIRa5mCHqTya+p/hnfyan8PNMJj+zrBH9n2quN2zjcPrXzBG4Fzu3Z719FfCvVNR1HwlaabY2KxR2kJLXM5wjEsSAPWuPD1FCWp0V43iegqEiG5u3djRWBoviOKaW/GsQxwfY38vO4sXP+yO9Fdirwkr3OXkkuh414f1O0hia3tr8gTzKAr4KuvofQ1k/EHU7eXW49LszGlnp4IwvCmQ/eP8ASsCWTTbEQ3KTypKGBEaDOcDIOT71hanfTajeyXFwfMlmcySNjGSa8eimotHobu5tROm1UDBg3O4dAKv217rOvRW3h/T2mvVjJ8qBThR3P+TVz4deBbjxbcu0jSQadCQJWTrz2FdR478K2fgLSrW60O8mhuZrghXBw4XacjIrdUZRXtFsZzqxvy9Tc+Hnhbw9aMj3CPPrSjLLcpgIRwdg6HB716Owrwrw3rJ0vRom1ZbqOW6mNxaXg+ZkxwzAdwT1HevWdJ8TLqbRI1pOFlj8yO5Vd0Uq/wB7jlfoa9DC14v3Opw1oSb5ja8vdkEAg9jTFtEVt6Fkb2PH5VJHIksYeN1dT3U5FSDNejc5SJTPH1CyD1HBqVJoz97KH0bilzQUDrhgCPekO5JtB5zn6UoFQfZiP9VI0f05FYmteLYNEuFsji7v5BlIIz831PpUtpK5au3ZHR4wR71U8xvtj+eph2nZGG6sPWvNtc8WaxqF6ILeYWKquSVOSG9Aa4+w8Y+IdH8QR3k882oLL+5ZZXzxngj0rysfWqKi6uHabWyfc9DD00p+yqxav1PoT7PG212jBdcjJHSlIxXnK/E65gv4bJ0+zkxje1wNwyTxkjpXZ3Oux2thHcTWdyzMBnyF8xTnuD6Vhl+OnOkpV4OLfzRpisKlPlpyTt0LFxp1rdyF5oEdyjR7iOdp6j6VTtfDel2lnbW6WcZFsGEbEZIzwa1LaSC+TfZ3Edx8u4hDyv1FKcg4IIPvXsRdOpqrM82UZwdnoZkmh2ZtrO3WILHZurwgfwkVbmgSSRZWUb06N3qc01h1rVJIy1KVxvZNiHDvwD6e9Y93bxeHgbq0TZDcEJdIozx/z0+o71tWh3zSTP8AdcYj+g7/AI0bVkLuy7lYbQD6Vzzj7R3W/TyOqElTVnt1HrEYI1ksyHjIzszww9RTlniuEweQflKt1HsayrK6bSL4adKStpMf9FkP8Df3D/Ssu+1m5j8VJHLEyRY8stt6j1/OtaF6qa2a3RhiGqTUt09mdBolyunXD6ZcZFlLIREx/wCWL+n0NX9Rsnlt57aQY3oy49ciqJgN1DLHPGTu4cevvVnR70iRdGvXZpUH+iTt/wAtB/cY+ormcfZN/wAr/A6U/ar+8vxKGkOZvDdnG5+YARN+B5/lWk42tvHToaz9Ni8jUL6yYFfIuGcA9twz/jWrtzXRQf7tGFdWqMqWoZNbnjxlLiDcMnupqj4pmEHhjUGPAMLD8xipbu/gstWsFZld/MKbQeQCO9QeJ4vttk9oil08mSV8c8Kpx+tcjrRpupG+v+Z1wpuo6craf5Hg+upi7gPrEKpAYFX9ZIea3I/55AfrVjQ9M/tB5gFUmNd2GOK+eqazZ+i0bRpJlOzu1t7PULeSBJkuolT5iQUIYMGH+FQBhtFO1JljuAiADPYUtlaXF/dJb20ZkkbsO3uayqTtHUajGLcu46GCaZgIkMhJAwo5ruNFsJrCPE5AkYDKD+GrWjaJDo1tk4kuGHzP6ewpTJm7f0ArLLMd7THQpw2ufP51U58NOx5HpQx8QLX/AK/x/wCh175jmvA9MP8AxX9qf+n8f+h179XLxj/Hp+j/ADOTJ/4bAKSOBS7D6H8q85+LNxPb2+ltBPLDuaQHy3K54HpXn0Da5cx+Zby6hKmcbkdyM1xZdwzUx+HjiIzSv5G2IzGNCbhJHrHxNmSDwXKjsFeWaMID1JByf0rg/Depyad4W1u4jOJB5aofQnIzXN3seoIyf2gbncRlfPLfpmrMesGLw7LpSWyATSCR5iTuOOgxX6Bk2WPLaHsZSu73PAxuI+tSuloXfCvha58V6jLGkwhiiG+WVhuIyeMDuTXaH4Q2mzA1e4DepiXH86g+D5GNVA6/u/616d2r47Pc8xmGxsqNGVoqx7GCwVKpRUpq7Z4Dreh3/g3xAkLTgyKBLDNHwGX1/QgivY/D2pJqegxtI6Ri4jEy5OArjgj8efyFef8AxfcnxLYAcYtB/wChtWHaeN9RsNJt7G2WFFhUrvZdxPJP0719jhGsyy+P1j7a1PExMXQxF6W8We4RTwKNr3EYP1q3GiTAGN1kA/uEH+VeBDxxrwbd9uB9vLXH8q1dP+JGowOpuraCdR/FHmNx+I4ryZcLYXltTm1+J1rNMQneUUz2xrcKvUZqnIm1sY5rK8MeO7PX4fJeYu4HKuAJkHr/ALQrfljAkUghkcblcdGH+e1fIZplFfL9ZK8e6PYwmOp4nRaPsZ9zET82OQMUfLG8cjMAFGSTVzUfLt4PmIGe3c1534v8bJpYNvbFZr3GAvVYvc+p9q2ybIquOftavuwXXq/Qzx2Yxofu4ay/L1NTxj4wg0q22s3mTkfuYM9f9o+grzDTdM1Xxrr5VWMkjndLM33Il9/b0FGh6HqvjPWH2uz5O6e5k5Cf4n0Fe36Jodl4e0xLKxj2qOXc/ekb1Jr6zNs5oZRRWHoaz6Lt5s8rB4GeJm6tTr1/yOX/AOFU6B9iEQlu/PxzPvHX124xj2rz3W9D1PwVrqK0hB+/b3CcCRf8fUV72BXD/Fn7P/wicHmlfPW5Uw569Dux+H9K+byHP8XPGRo1nzKX4Hp47A0lScoqzRreDfE0epaGtxJhN2VkUfwSDuPY1xHxQvpTNaWoYiOQNK3+0c4Fcvo3im90Kyngs1jzM4Yu4ztwOwqpq2vXutyxyX8yyNENq4ULgH6V+lxo0oTlUS957/I+VSqNqLfurY7fwT8PLDVtEj1TVGlcTk+VFG20BQcZJ9zXQ3Pwt8PTQMkC3FtIRhXEpbB9wetafgJSPAelj1iJ/wDHjXQBfnA96/JMfneOjjZqFRpKVkuh9jQwdH2KvHoeBaDJPofjOKEOMpObeTHRhnaf8a9Yls1nuBL5oXK4I2knI/8ArV4zd3j2/iS4u48F47p5FyMjIcmr0nibxJqkh8q7umJ/gt1IA/Ba/W6VZxpqcn0R8bicMq0rHrqWIUcXCg+6kUktvPHGWAEkY6sh3Y+teRnVPFNkPMkn1KJR3lVsfqK2tG+JF7ZyKNRjFwn/AD0j+Vx/Q1vDEc+zucM8vcdjv4QQCwHamxNtDVNp2p6drtl9ptJkO7jeOOfRh2NVZgUdo8Hf0xXRFqR51SMqbsx8YBieQ9zQ6BU8yfCRgbsE449T7U+e5stKsPtF7Mkaxr1boD/U15f4o8YXGuytb22+GzJxt/ik+v8AhWcqltjqo4aVR3ZZ8WeMWv8AzLDT5CttnEko4MnsPRf51p+Cvh1/aMCalrSOlswzDbg7WkH95u4Hp61c8D/DrYY9U12H5uGhtHHT0Zx/T869NPJya/Oc+4k5L4fCPXq/8j7fL8sUUp1Fp2OE174W6ZeWbPo6myvFGVQuWjkPoc8j61wPhnW5/C+vmO6V0g3+XdRHqMHBOPUGveccV4J46ure78b6jNakNGXCll6MwUBj+YrXhXNMRipSoVnzJK9/0FmmFpwipRVrjbua98Z+K0hh+/cSFIUJ+WNOv6Dk120Xwfs/LXzdXuC+OSkS4z7ZNcn8OJo4vHtj5hx5gdAT6lTivc+O3Sp4mzfF4KvGlQdla4ZbhKVSm3JXPOz8H7H/AKC9z/36X/Gmn4QWX/QXuf8Av0v+NejZptfKf6yZl/z8/BHq/UMP/Kecn4QWf/QYn/78r/jSf8Kfsz/zGZ/+/K/416OaSn/rLmX/AD8/BB/Z+H/lPM5/hBEIm+z6w5l/hEsICk+5ByK46wuL3wl4n2TgxSQSeXOgPDL3+oxyK98NeGfEC4iuPG9+0JBVSqEj+8FAP619dwxm+KxtaVKu7pK9+x5WZYSlSgpQVh3iDxVea1fG2sXljtd22OOPIaT3OOTn0qlceFvEemw/bJdMu4UHJcDlfrjkV1nwl0iOe8vNXlUMbfEMWR0Zhkn64/nXqW30rbNuJPqWK9hThe25lg8tjUpczdjwzSvHOp2BVLhhfQjjbIfmH0b/ABr0nw942tdVQJBNubHNvMcOPoe9Wtb8C6JroaSW2+zXJ/5bwAK2fcdDXl/iLwTq3hhjcjNxaKfluYc/L/vDqv8AKu/B5zgczj7Ke76P9Dmr4Cthnz0/vR7fFLFcxl4m6feU9RSFea8u8F+M7me8jsb2XdP/AMsZj1b/AGW9a9FutZtre0M2ArBcsX4WP1z615GO4emqq+q/C/w/4B2UM1Sg1X3X4l5bJ5kLIpOKwLid01Z7bkFYiT7ZOB/WuM1b4nBrhltoWugON8jbV/ACotP+IsEjql9avCpP+sjbcB+B5r0cBw9DDVY1pzu106HJisyqVqcqcI2v5nN+Mbua/wDFM8bEkRP5ES54Hb9TXpek/DrQbKwjS6tBeXJUGSSQnGe+ADwK8u1KWK68YyS27iSKS7Uow6EFhXvxBDGuLirG1sNyQpSavfY68poQnFuavY5DVPhzoN7ZyJa232O4wdkkbHAPbIPUV5hoOsy+HdXaQqXTDRyxA43f/qNe+Hjn0r5vuH33czersf1quFsbXxKqRqybta1wzSjTjy8q3NafUdd8UXphhWebuIIAdqj8P5mjSvDdzd+KrbRtQWSykkOXDjDBcZ4+uK7j4TXtv/Zt9ZhFW5WQSM3d0IwPyIP51c+ImmSLa23iCzG2701wSR3TP9D/ADNb4nO5xxksFbl6J+dtDOlgY+xVVfcR618ONIOhzDTbeSO8jUtG5kLFyOxHTmuK8E6p9i1n7HKxWK5+TB6B+3+Few6ZqEeq6XbX0J+SdA49vUfgeK8Z8c2MeleM7tLYhVYrMAP4C3OPzrl4czKvUqzw2IbbWuv4o1zLC0+RThomex2o3RAngjg1aVAOa5/RdX8zTYJnikd5IkZgOOSM1NN4lt4XKPPaxMP4XlGa5sw4fr1cVKdBe69RYXNKUKKjVfvI2ytUdR0m21OEx3CZI+646rVKHxNDLIFjktpSeySjNa1tdR3SZThh1U9RXmV8pxeBj7VrRdUd9DMKNaXLB6nnOsaJc6TL843wt92QDj8fQ1m44r1q4ginhaKZA8bDBUjrXBa/4efTXM8GXtifxT2NdeDx6q+5Pf8AM9eE76MwgCWAHUmpnLQeaj8ORtI9OahxQRkV6lza1yGRSwzXp3wbhn/tLUWkGU+zIEP/AAKvPLdC1xCu3OW/OvSfg8zSanq2TxHDEoH4muvB/wARHl5q/wBxJHqiw+1SiIDtTQ5FBlavddz41WRIFpwFQeafSgyMRxU2ZV0WTikGKrB2p+8mjlFzFlWAp24VUDmoNR1a10uxe7u5fLiTqTUtW1Zalc0GcVHJiSNkzjIxXm/inxhPfy21vo00sTdWxgE+lU7P4h6zp5jt7+yS5SPPmTD7wHqe1ee8fRjPkZt7KbVy1c/D/UX1NoILqI2byNMAUzsbtWfNrPibwZFZW0hhgsUkZQoTO8A8/T2qf/hb8pDpbWIWXk5IyCKz08WT6vo01nc2izSO7XDXEq5Kr3x9OgrkqVsO3+6bUjRQl9oseP8AxbpHi7wbcWUdncmZMSROyjAcfj6ZrwGKdIr9oJI9iuMdO9fQGgy6fKt1qOp6QgiEWYIV4JUcFj71xvxL8I6dFBbeJNFt2/s66OGBB/dv/ga0h7Sa5qjuXFxT5Udb8KfEOr+ItMm0yXVkiOnxKkcZhDOydAxJ646flXL/ABc8NWnh+y0yOBmkmnaR5ZW6ucj8q47wp4ln8LeKbPVIlJRDsljz99D94f57iup+Mfiq08RWuizWBAhdHdcsC/XHzDtW7nGVOz3IUHGpdbHnFtG3msB9BXrGk6o+l+GbO1/tCSHbb/cXJDNnOOOnWvLdKOb2LPPIr0q1tYv+EWSQkC6mmBj8zgEZxwa8jGzcYq3c61G+5f0DxDbNfkXYMjuMCRzjB9AfWism+ni0KwvIbuJbm5dh5aq3yhu9FcEJVbe5sN8vU8pmkd5k3EDHAz2rYgtJHWLyoTKWPzBRkn6CsmOHzGDEc5rr/Dmup4e1qy1CS1W6W3O4xE4Dcete7dXSZGyujtNPuNKttE0rUPD2uRaTqkTeRdQ3Um1ZT1+ZfTjFenRanoepLbxX91pVxfBANiyLIMkc7c+teL6tpNr431kavpOnyaXp8uftTH995cnJLbV5xjFclpS20OqQ/amdbUSASNGPmC56itvrLpPa6ZwuHPrfU9i+KPhG6u4ItTsxFFZ6ZbMCg4wM54Fc54QttVn8HX2o6PNLDqWlSZhZDnzIyMtGR0PrXpmn6jZeNPBs9rYySKrxfZ2Mo+YcYz71p6Doll4d0ePTrGPbEnLE9XbuTXV9VVSr7WL0aM/a8seVnFeBtcuLzX7mw1aD7FqqLuYINizDrkr0zz1HWvQgG9ayNU8PRXniHT9ZgIjurVtrkf8ALSMjGD9K2QK7KEZQjyydzCdm7obzmpFpMU5RW5NiDULtbGwluD1QcD1PYVxVxpIjhlurlEN9dEfvSOUzXQeJdzvp9qoJEs25seijNZt7d2/nzW815brIpjdUZwCADzXDiW37q6nZhkl77OV8Q6DNpSxOs6TBlyMcGuV07S7m4uIGuIHWKba8Tn7uQ3rXqnilbW8trZhJbtGfl3I4yOK0PCtpbnwdYo8aSqIu4z3NcdTD81OcUdMazU4yZ582hy3Xiq9S5tFiiRI87nz2611HhG/k0zV28P3U5kt5FL2jE5xjqlUdVWG08XXCXFu0yyQxbQM8cnk1f8Q+H1XTUv7SV7W4tiJUKH5gB1/TNZYGco0oNdi8VFTnK/c6u50i1nbft2SDpJGdrD8RTEl1a1l+Z49Thzys3yyAezCq8Y1WK1jZZV1CIqCCfkkx9ehpYNSiaTy3maCc8eVcjaT9D0Nd8nSb/eJxff8A4JyRVRL3HzLsW49XsJH8qdpLCbGdlwuFP0YcU++jlHlxAfLLyXXkbfrVeadJEKTw4AHIYZFc/FrUcE8g0hrkTdBFGvmQke+eBTqOrSV01JfiKCp1HquV/gdMyIxVcey47VJs7DpWDp/ia5JmbUtJlDLL5bS22GVB3AXrXQWU9nqZxYXkU75x5ROyT/vk81VDEwn70tH5k1sPKK5Vr6FS+sIr+1aCZcqeh7g9iPeqFtJ58slheoDexphZCP8AWoOjD39a35IXiYrIhQjsRWdqdibuEPC4juYjuif0P+FbVE9KlPdfiuxjSa/h1Nn+Baw2ElX74GCPWo7uG3nWOSZtiZyGzggj+tV9Fv5dQtnheMRXluds6t0Q+vuD2qWRVgu8Rkzu/wB9mGQnv7VcZRqxuuopRlTlbsQy6vazanLE8n/EykxgKuTOB0/Gpvs91NzNKYU/55IeT9WrktT0cr4403VY7h40djBvB53DJDV3VrcR3YaOUATp94LxuH94e1cNFSpzlTntfQ7KzU4RnHe2plXlnDPH5UUKo0P744HOR0qO+kin0nVNSQYRrZkTHA4U5P51P5b20Go3gfIdiqhvbgD86x3R08Jz6YwYNaxzGUZ/2SR/OoxPIq0brdf8MXheZ03rszxfWF2S2wHP7oVZ0a9+wGSU91K1FqqGSSBgpOIxn2qxoemnU70W21iD1x2968Kq1GV2ff0pL2KcjJt7K51fV1gt0LOxz7KPU16ho2j22i2vlxDdKw/eSEcsf8KsWGi2uh23kwLl25kkI5Y/4VOTXzOPxjqPkjojjqVufRbEE7HFZi83jY/u/wBa3YtOmvFJUbU/vGudguUk1K4t9jpNCdrBvrXoZBg631unWcfdueDmlaH1ecL6nlln8nj+D2vx/wCh1773NeBxL/xX8Y9NQH/oyvfcckVfGX8an6P8x5N/DZ5v8Xwfself9dJP5CpPh3/yKuM4P2hv5Ck+MB/0HSv+ukn8hTvhx/yK7H0uG/kK+r4Wf/CdD5/meJnivUl8jh9YmuPEXjJoA/zS3At488hRu2j/ABr1mx+H/hu1tkhfTUuWAwZJiSzH1615GZxo3jgTzAhba93t/uh8/wAq9/gmhuYEnt5VlicbldTkEeteFxdisVRlTVKTUXfbuenlFKlKD5kmU9N0HTNHEn9nWUVr5uN+wfex0q8RinKQx4IP0pxWvzirUnOXNUd35n0MYqKtE4LxZ4KvPFni6CUSra2MFsqPKRkk7mOFHrW9pPgfw/o0SiHT455R1muAJGP58D8BW6ODSswVCxIAHUnoK9OebYudGGHjJqMVayOdYWkpOo1dsgNpbBdv2aDb6eUuP5Vkar4K0DWYmE1glvMRxNbgIwP0HB/EVsRXMFwT5U0cuOuxgcflU4rlp4zFYafNGbT9TV0qdRWaTPB/EnhrU/BeqxSCVmiZt1vdRjAOO3sw7ivR/B3jJtW0RxKsbTRf66NuAG7SD0zjmui1/RYfEGg3OmTAfvRmNv7kg+639PoTXzwZbvT5bm2EjwM2YplBxnB5B/EV+qZHmcM3wzhXScluu/mfLY/CPD1FKm7dmd74u+ILSySW2mzGSQ8Pc9h7L/jWP4T8C33iiYXdyz2+n5y0zfel9Quev16VteB/hyLuOHVdaT9wwDw2x/jHYv7e1eqoioioihUUYVVGAB6AV5mdcSwwyeGwW60v0XodOCyzm/eVf+Cytpul2ej2EdnYwLDAg4UdSfUnuferJp1cl4v8eWXhuNraHbdakR8sIPEfu57fTrX57RoV8fW5YJyk/wCtT6CU4UYXeiRqeIPE2neGrEz3smXb/Vwr9+Q+gH9a8P8AEHiG+8Tak15eNgAYjiX7sa+g/qe9RN/a3inWjLI0l5dynr2UfyUCu2bwlDpXhC+XAnvni3NJjpg52r7cV+r5JkFPLo+0lrPv29D5TH5l7V8i0RnfC/RbXVvEE0t5Es0dpGHVHGVLE4GR3xzXsX9m2BXabC0I9PIT/CvG/hnrtpo3iGaO9mWCG7i2CR+FVgcjJ7d69bbxHosQ+fV7Ff8At4X/ABr5Lij628d7nNy2VrXPYy32XsdbXL8cSQxiOJFjReAqjAH0FHI5xyKfDJHcQJNE6yRuoZWU5DA9xSla+K5mpXe57CWh5/oXwvsIZGvNaP224kcv5IJESZOcHux/Su4trWCzhEVrDHbxr0WJQoH5VNjFUL3XNL01tt9qNrat/dllCn8utehiMdjMfL3m35L/ACOeFGlRWisX8sV2k5B6g8g1ynib4e6Vr8Ly20Uen3/VZY1wjn0ZR/Mc10lnfWmoQ+dZ3MNzF/eicMP0qzWeHxuKwNTmpyaa/rYupRp1o2krnz7Z3OpeC/EjxTxtHJE2yeHPEi/145Br0fVPE+m6dpcWoM4k85AYkX78noPwqD4t6LHPpEOsxpia1YRSkfxIx4z9D/OvNNA0W78SavDp1qfmwSXY/LGg6k1+y5ZmsMVglipO1t/Kx8ZjMBy11DfsTX2o6t4u1iOJI3mlY4it4hwo/wA9Sa9P8G/D220LZe6iEutQ6qOqQ/T1Pv8AlW34c8J6d4ZtPLtE3zOP3tw4+eT/AAHtW2Bivgc64mnir0MLpDv1f/APoMHl0aNpVNX+Q0qc560hYKCSQAOST2qLUNRtNLsZLu9uEggjHzOx/T3PtXjHjD4gXfiJnsrDfa6bnBHR5v8Ae9B7fnXiZXk+IzKpaCtHqztxOKhh43lubXjj4iecJNK0Kb5TlZrpe/qqH+v5Vxek28NkYtU1GIvbI2YounnsO3+6O5/Ct3wp4HlvmjvNTRobQcrF0aT/AAFZ/ju483xNJbxqqQ2iLDGijAUAZ4H1Nfr+X5bRy6j7OkvV9z5Cvi5YqpZswXmk+1m5gBhff5i+WT8hzkY+ldPF8T/FSRhDcwSYGNz26lj9a9Y8L6Ba6BoFtbRQx+cY1aaUqCzsRk5PpWqYIz/yzT/vgf4V8TjuJcHWqONShzqOzZ7tDL6sI3jO1zxM/E3xUf8Alvbj/t3FJ/ws3xUP+Xi3/wDAYV7Z5Cf880/75FH2eM9Y4/8AvkVwf27l3/QIvw/yOj6nX/5+s8SPxM8Vn/l5tx/27rQfiX4q/wCfuH/wHWvbPJjz/q4/++RR9ni6+VH/AN8ij+3Mu/6BF+H+QfU6/wDz9PEJfiP4nmgaI3sabhjckKqw+h7VzBYuSzMSScknqTX0t9ni/wCeMX/fA/wrifiR4Ys7vQZtVggSG8tMMzIoHmJkAg47jOc17OU8Q4P2yo06PJzdUceKwNXk5pTvY4/wJ41g8MNPa3sUj2lwwffGMtGwGM47jH8q9d0rWNO1q28/TruK5Qddh5X6jqK8I0HQG16eeCO4WKSOPeu4ZDc4wfSmXem6x4X1BZszWkoPyTxNwfxHX6GvRzbhqljpuvTlyzf3M5sLmfsbUpapH0R2pjIrqyuoZWGCrDII9DXmHhn4rOrLbeIUyOgu4l/9DUfzH5Va8YfEiy/sx7LQ7jz7icbWnQELGp64J6t/Kvhf7Bx0MSqPL8+nrc9v67RdNzv8jhZEhg8asmnf6lL3EOPTfxiup+IeqGG2g02N8NN+8lx/dHQfn/KsXwdpypO+uXv7uzsgWDN/E3t64/nVBhd+MPFYjiB8y7k2qO0af4AV+wXVCleb2W/ofHOPta2h13gLwLYanpX9q6rE06ysRDDuKrgdWOOTz/KtPxB8L9PuLV5dF3WtyoyImYtG/tzyDXa2FjDpthBZ24xFAgRfoKnJAGScAck1+T1s/wAXLFutSm7X0XSx9dDBUlSUJLU+ddPiddetIZFKOtyisp6ghwCK+i8cn614MlzHqPxES4iGI59RDL9DJXvfc/WvT4sqOcqLlvY58sikppdyGb5YXb0Un9K+crOW3/tDddKzQNuDbRyMg8j6HmvpE81zOseA9B1gs72gtZ2/5a2/yn8R0NcXD+b0MvlKNVO0rao1x+EniEuXoeUeEtaXQfFFtdu5FuxMU3+43f8ADg/hXrHiXxBpFj4fuWnuoJhPEyxxI4YyZHGAP515/rnwv1fT90tgy6jAOcJ8sg/4Cev4VxckDwTNFJG0ci8MrLgj8K+sr4DB5xWhiqVTbe3U8yFerhIOlKO5taP4z1rRNNNjZzRiHJK703FCeuKZpOk3/ifVy8jSSB23T3D8gDvz6+1dD4U/4RWezjtrmBDek5Y3PRj6KemPau4SCO2iEUCLHGOiqMAV9JQwVGnN1IRSb3PFxGNnbkd9Dh/G2svYeVo2nu0MaRr5hU4JGOFz6YrL0/4f6/qVjHeRwRJHMNyebIFJHrioPG53eKbkeioP/HRXtmnLs0izX0gQf+OivBz/ADOpl8YukldvqenlmFhXXvHier+Ddb0G1+2XMCiFSAZIpA209s45FdZ4D8RT3tu8Nyxea2xh+7IfWuj8fceCNQ9wo/8AHhXCfDlR9pvyf+eaj9TV5NjZ5nhpSrJdV+BOY0Y4aS5PU9c3hlBB61G8aSoyOoZWGCD3qKFsxjnoKmBr8wqXhUaj0Z9VB3imcJ4g0BtNk8+AFrZz/wB8H0NYRr1WZI5oXjlUMjDBB7159rWkPpd1xlrd+Uf+h96+ly/G+2jyT+L8zrpzvoxNMnUz28JQZ3Ehu/SvQ/hBIss2rbEVUjSJRgcnJYnNeX2Um3UoD6Z/ka9M+CoPla0T/eiH6NX0uD+NHmZqkqMmeo5FISKQj5qSvcsfGC5FGaTbS4pDEzRk0u2lC0AA6VS1bR7fWbMW1zuMe4MQO+O1XwMCl61LSasxrQ8u1rwNpfhiwl1N9TeFjJnEj8MvZB71ycN6yTMdUtrmzsblDJEAOZB2617brFxoNvHGda+ysIzvQTgHHuAa5jx/qmkaj4aV7C6snd1CKoAMmP8AZ9K8nFUKUffVk0ddObehxdjYab4jtnWwuZIdRkI3xOAoVQOgHepfCWh3Wl69GNcE0MK/vI4Su4TKDz/SqmneKLnw4sdppukWxu0HzXso3Mc+grWm1m9uYEu9SW4e5ddhlB2BF7gelebWxeHpKM7Xl5HRCnOTab0Oi8UeLtGv9DuIbG3SRy/k5aPAA71jzanNqngU+HZoi0sx8tHaMkKnUY9xWdbTeHp7aWNrSY3CpmPD9W7kmrN1rerS6ZGljdRxwWRVslQG47Z71msbOcueTsWqUY7HiGrRPp15LbXClJInKEEYINUtUne5sLcErtt8qu1QCQTnn1ruPG0cfiKY6gUjW5j5fyv4x3NcLeJiFgPWu+lVU1dDaJ9MnMSRywpxu2kn1r1LQrWefRrd5tyhlZoiwyrDP6V5RpzD7KEJwVevUNFM5sLC1jx506bFBfABz1PoMVyY6DnC0dy4uyNW58NRXNo7mdUSZw8gxzx6Giul8L+F4/EV3cWyqJrBIhFLcvJgh+5Qf1ornp5diHG7mkT7SHY8DhsZHeKK3G5pGAFXbXTb29hutkBJsUMk+P4FBxmul8FacWuUumYDYQFGOp717LpWi6bew3tsLaJBeW7RSsqgFgfWvUjR9poKo+VXPBdHi1GC0utVsJnijsjH9oCSFCys2O3UdvxqfxKtxd3smtDSxZWN2+yLYuEyB0z617Z4Y+Gem6FotzZXLfbnuyvnFh8pCnIGPSl8a+DW1/RoLGBjBBbFpRHGo+ZtpwK2+pS9nytnH7T3jzjwP4/nshYaPHAm6IspDMERkPJZmPcV6Rpvi2a81NLSbSmRZORNBOsygepxyBXmngP4b3Gs+IXn1CCW3s7KQq4YYLuP4R7etS6V8P8AXbW21XW9Mlls7+xuXW2jTgTKpOR7jFa0KtWMFdaEThFvQ9tEZNGw9MVieA/Ecnijw0l3cReVdxsYp0xjDj27V1Ai4r0o1FJXRjyFPZSge1XNntQEA7U+cOQ86+KovYNEs7uzneDy5tkjIcHawx1+uK8mtbiC21m2eafezkq5PzdR3r6M8RaNDrugXemyjAnQgH0PY18uavpF9pOqy2F4hhuIGwSe47MPY1PNaSY0tGjsdRtLiW3kEV3aiM/OoIKtgVzul+KNXsr6xtra+lhh8wKVVjggtyCK19Jvk1Gw+zTygzqNgXGC/wBK5VkEGqw5Ujy5RkHthq2qRUoS9DCMnGUbnpPjvXNS03xfi1mVQbaM4KA7utUIvifqQkkW70+3uTKhiyCVxnjpUvxNieTxDZzQgkNZqSR9a5/wjoVxr/ii1tkQmNXEkrY4VQe9cmW0acsHTlJdDbGVqkcTOMX1PoHTVZdLtQ3URLn8qfdWsV5EYp4lkQ9mGatCMKoVRwBgU7y+K6209GZpNanDa14TcXVnJa6lcRxGURmCRi8eD7dhWtam50ttt9piogH/AB8Wi7lx6leorW1CPMcP/XZP51aLt9nP977tcX1aCk5U/dfl/kdf1iTilPVHNaMbnVba4ezjE1vLcOVnX5dpz6daR7O5eYf2gBI8TFS3k4IPYhl5Falpp0DrKBuhlinba8R2kU+5utW09muBsv48BSCNjj39DWfPVirTjzLy/wAi+WnJ+7KzKA1zU9OmSGBxfwsc+TMfMx/wL7w/Wra+ItLkMcV2kmmzt1Zxvh/Mcj8aliOmyysLhhHdydROvlt9Aeh/Cs54vtN2wsd00qMUO7/Vw+pOep9qUZQetKVn2/4A5RktKkbruSavplzuj1fQp/tLsNsxhw3nRj0HqO1XbOeOWFfs8irkZw3Ws1NJTTSW0+7NrdDrPCxUn6r0NEviCfSomn1i1g1C1Aw0tuPLmBP8RHQ/hSUqtCfPJXT3t+YNU60eSL1W1x2o2bRRx7yGjW5SVWz905wR+taM+nSwyie1cebBlo8n9D7GqtzcWOs6HcjS9QRpvK8xYZlKSDHOMHrUl7qVzBYwy/ZJpJnjU7UHXNbwrU685JO90jN0p0oJtbMjsb9NUhsYQNh81nuIz1QqckH8azrnVYr2+8Rx24JV4G59Sq4NUV1VLDxpdmEx+WkSW7xPwzSHJ3fhnFB+w2kapCyWoMEwuS8gLFmH+NeXWrNyUb6xf3rY9HD0r/CtGjm/C2nadqEc5urcSsEVfm7deldFpPhpdNuBHAmI3O5pD1xWZ4GtxLcyDI2KqMffrXenAPFePTwEq9epKq3y3VkepisU6fuRIRZQKf8AVq315qrJo9u8+8ZVe6joav5zQRkV7E8HQqJKUUeSq007pld9qptQAKOAB2rmNYtLdLo3KRKsznDOByRW5FYx6XayLG0sis7SHcdxyewrJ1hcxK2Mc16GFVpxRxYv+HI8KQgfEND/ANRAf+jK98HWvAmT/i4QH/UQH/oyvfSMEivjeM/4tL0Z7WTfw5fI87+MCf8AEs0tv+mzj/x0U34ct/xSsg/6bt/IU/4vt/xKtMH/AE2f/wBBpnw5APhWX/r4b+Qr6jhX/kXQ+f5ni55/El8ij4v8IyalK2o2RXzwv72MnG/A6g+teeRtOrCGJ5ck4CIx5P0Fd74+8RNBu0i0fDMP37jsP7v+NWvhf4UErDX72PKqSLVGHU93/DoK9LNsZRwVCVaor22XdmGW0atW0f6sdh4C8OS+HdA23Ls13dMJZgTkJxwv4DrXUUxafmvw3FV5YmrKrPdn3NOCpxUV0Of8VeLdP8LWXmTnzbqQHybdT8zn1PoPevGdW17XPFd7tnmlkDH5LaHIRfwHX6mtz4rx7fGysB962j/ma6DwjpVvZaFb3EafvrhA7uepz2+lfq3DmTYenh4Yhq8pK9309D5XNcfOEnBbI85ey1fwzdQ3Oyewm6xyKcZ/Lr9K9x8FeID4m8Mw3sqqtyjGKcL03DuPqMGuF+IksSaFBC+PNeYMg74AOT+ta/wejdPD1/IQQklyNv4KM/zrHi7B0XhPbW96LVn6l5NiZznZ7M9ErxXxFo0Unxi+xOoEN3cxyEeoYAkfnmvaM14v8Rb57L4lpeQ4MlqsD49xzivlOFXP6xUhDrF/8A9jMlHki5dGj2QDAwAAB0HpThVPSdUtdZ0yG/s5BJDMuRg8qe6n3FXa+XqxlCbjPdHoxaaTR5r8QfH15pV9JoulxtbzhQZLlx0BH8A/9mrz/QtDuvEWovGkqhvvyyyNk+59Sa9017wzpniOz8i/gyy/6uZOJIz7H+h4rxzxB4W1fwdqCzq7tb7v3N3FkD6H+6fY1+ncLY3AOkqMFy1Ot+vo/wBD5zNKNe7le6/I7/R9GtdDs/ItVyT9+Q/ec+/+FaG4HgjIPBFcp4e8bQX4S11ErBc9BJ0Rz/Q1011cRWltJcTMFijUsxPpX36tbQ+JqwqKfvHnHi/wxDpDfa7adBDM3ywsfmB9vUVW8G+En8U6wISuyzhw1xIB0H90e5pLy4vvGXiWOG2Qs0rbIY+yL6n+ZNe2+HdBtvDmjx2Ft82Pmkk7yP3J/p7V8jxHm8MvoclP45beXmfV5XhJ1mnU2Rp2ltFZ2cVvAgSGJAiKOigdBT2IAJPSnA8VDPzBJ/uH+Vfjsb1J+91Z9e/dWh5Z42+JTyvJpugSlEBKy3a9W9QnoPf8q4fT/DWra1vuLe3aVSfmmkbAY/U9TSeH7FNR8Q2lnKCY5JPmA7gZP9K9iSFYYVijQIiDCqowAK/d8syyhgqShSXq+rPg8dj6kp6nkmhapf8Ag/xMkuGiMcnl3MPZ1zyD/MGvodSHUMv3SMj6V87+Irj+1fFdy1t84llEabf4jwv86+h4B5dvHGeqIFP4DFfC8aUacZ06kV7zvc+gyepKUGpGb4ntEvvCWq27jO61cj6gbh+oriPg7ZQrp+o3oAMzSLFnuFAz/M/pXfa6wTw9qTHgLayk/wDfBryP4XeI4NF1iWwvJRFb3oUK7cBZB0z6Zzj8q4Msp1q2T4iFPo0/8zpxEowxVNyPacVT1e8l07R7q8gtJLyWCMusEf3n9qvYpOnPevk6coxmnNXS6HpSTa0Pm/X/ABJqfie98/UJsqp/dwrwkf0Hr7nmut8I+ErVYINUupYrpnwY41OUX6+p9u1df4v+HdhryyXdgqWWonkkDEcp/wBodj7j8a8vs7zWPBusNDPC8TKf3tvJ91x6j+hFftWS5lg8VSUcOuW32ex8bmGGrxvzPfqevA5ya8o8eWj23iqeQjCzqsin14wf1FekaNr1hrtoJrR9sij95Cx+dD/Ue9V/Enh2HxDYrGzCKeLJikx09j7GvopLmWh4FGfsanvGx4d8X6VrWkW8n2yCG4VAssMkgVlYDB69R71ptq+nL11C0H/bZf8AGvDLnwTrcMpX7F5oB4ZGBBqufB+tk/8AILl/IV+f1uDaVSo5RqNJ+R9ZDOkopNL7z3r+29K76lZj/tuv+NH9uaSB/wAhOz/7/r/jXg48F64emmP+a/405vBetxxs76cURRkszKAPxzWf+pNP/n6/uL/ttdEvvPdDrukZ/wCQpZD/ALbr/jUtpqdhfOyWl7b3DIMsIpAxA/Cvm1o1RiCF4445r2X4aeGm0XRXvrmLy7q+w20jBSMfdB9z1/KvIzfh6hluHdV1G30Xc7cLj54ifKo6Hbt0rm/HlwLbwPqTHrIqxD6sw/8Ar10favN/izrHl2tpo8Z5lPny+wHC/rn8q8TJMPKvjqcY9Hf7jqxk1CjJs534eKTrF04+6sOD+JFegTQxXMLRTRrJGw5VhkGuU+H2ntDpU14wx9ofav8Aur/9cmuv6D2r93pqy1PzfEyvU0OJ1j4fRSyebpcogz1ikyVH0PWqll8PZI5PN1O8ijgT5mEZ5I+p4FdXqnifSdKUia5WSUdIovmb/AfjXAa54pvdfkFvEhhtycLCnJc9s+v0qJuEdToo+3np0F8Ua9FeLFpmmDy9NtuAFGPMPr9K9B+G/hNtG086nex7b66XCKRzFH6fU96oeCPh2baSPVNbiHmr80Nq38J7M/v6D869I61+a8SZ9GonhcM7rq/0R9dl2AdNKpNen+Y2uV+IOtjRvC0yo+25u/3MQ78/eP4D+ddTLIkMTyyOEjQFmZjgADqTXg3izX5fFfiNpIQxt0PlWyd9ueuPUnmvE4dy543FKcl7sdX+iO3H4hUaVurIPCaBvF+lL/08p/OvoE968C8ILjxtpKt/z8r/ADr30nmvV4xdsRTXl+py5T/Dk/MTNIear38rQadcyodrRxO4PoQpNeb6H8WWQJDrlruHT7Rbj+a/4flXzGEy3EYynKpQV+XfuenUxFOlJRm7XPTjxWXrHh/TNdj239okrYwJBw6/RutT6bq9hrFqLiwuo7iPuUPI+o6j8auYrnhUrYWpeLcZL5FuMKkddUeO+K/h7caHbSX1nN9qsk5YMMPGPf1HvVvwFrs1x5mmXLmTy13xMxyQO4rv/Fc0dt4S1OSXG37Oy89yRgfqa8i8Chv+Epg25wEfd9MV+r8N5jWxuHcq2rTtfufJ5thqdLSPYi8aHd4tvfqo/wDHRXuVsMWUC+kSD/x0V4V4tOfF19nn96P5CvdoRiGMeiKP0rxuMXpSXr+h3ZMvdfojmviM23wPee7Rj/x4VxXw5XMl+fZP612XxKOPBE/vLGP1rkPhwvy359Sg/nXdwppgm/N/kc2dfHb0/M9Jt/uVYFQ24wlT1+c1pXqS9T6aC91Fe7heaLakjRn1FRXFnHd2TW043Iwx7g+oq3TWFKNWUbNdB7O5xkHhm8ivZDj5IgxD4yCMV3nwetZLa21cSgAs0TDnPY0y2bbb3menkOf0qX4P7o7XWBIRgyx7Mnk8HNfomUYj28Yze55mZVJSpST8j0VhSBTmnUZr6a58sJilCmgk/jRv2jLMB9TSKSHBKd5dQG8jDYVmc+ijNOM8xXIiCL6yHFTqPQl2470yV44F3SOFHua4nxRea7J4gtLWwuJBbScs0Cgbfqxp91p2padcG/uGju4TGFiS4lO6ST09Kwda0mmtEWoXWhr6xZaTrbIJYI7u5UYjONxXmuV1L4ewxatDNFavb26kyzXJkAIHf5ewrptO8QadFaLJey+RMR80cIAWM/3T6mt+H7Pf2vNpIIZUzmUfeHoaJqlV0auNKUdTwG4ee71S8ttBsJ762g/5bqM5qOOfVtUu1gvlnlit13yQA7CAOua+gxptvaWTpC0OnROMM8aqCB9a8L8UWuip4ot0tPEj/aZblo5XmIkUKB9446+mK8XEZfSi04nZTrS2ZoW8mjalbWjNGttHCnl7FGHOO5PeqN59gz5duzRsG4idv9ZVfUNYurq7MlxdRzLA2yJkiCA477ewqG5jgiiDuhediGEwPOPYV49SlKM3KTOhO6siLTIBa3k0cDMk92GilxhgIz1HtXnus2bWOoz2rHJjkK59a9BsobzUr0W2nQSCVQQzQoS7j3rmfGFleQam8lzayW8rDpIuCccE16GGjOMtdibrY5fTXtxMzTvhg6gJ/fGeea9rtjbQx2jyWKXEAdDsP8XH3cjmvD2izIQgXkckjp9K9C8Na9brGXupLuK6gRDbSQEYRhxkg1viE3G8Rp2R6hrWvf219hs4IX8OQuxT7RtKoygfdAGO9FcBYeIWv9agTVLq6u7GKbzZucsp9R9T6UVyKVSespGfMlsSp4quYptNt4tFtLBLhM7xGeD3Ar1TwjI7vlyCdnavJLzX18Z3UEAiitLqGLdHsPylx3r0r4carHqlmsoULKqlJV9GHWvZoNc6sTNtwZ3gNSqQahyKerYr1GjhTHxW8UKFYkCqSWIHqeppPLCjaoAHWnhxS7gazV0XoUrDSrWwuLqa3iETXbiSQL0LYxmroWgFc9aeDQA3bTWXFSZ4oyKAsVyOawvEvg7SPFMAS/hxMn3J04dfxroyqnvSeWvrVXJsfPc3wn1C71bU7bTr2OVrCRVXzMoWBGQeOlVj8JvFQcBrBHwfvLMK9s0yJIPG+spx+9ihk/mP6VukelYU4LV3ZtUlsmjz6fwTda79klku47ZYrcW8y7dzEjrjtXUeH/C+m+HLPyLGHDNy8jcs59zV3Sky12v92Y1fwB2qMFeFBQXS/wCY8SlKq5Mg8vnGKUxjFSkgdBSE5rsuczSM7UUAt1bH3ZFP60+RT9rCDox3U/UcCwkPpg/rTyFN2JOyrt/OhSsxON4lO0jP2q8H/TXP5gVZeESRtG3KsMGiBQL67HqVP6U6eQriOPmR+nsPWiD0CcdTKniTUrdtLlRZfLO2ZiM4Hb8SKiTw9LpkT/2Jdm33HcYJx5sTH8eQfoa01jW0uw6/dkAWQ+p7GrZPNKUIzd2hxnKOzOZPiG8tJPK1nRjEB/y2g+eM+/qKvfbdOv7WRJJ/NtZEwVC7iPxFa0igqeAfrXC+LtWOj2VxdaZZ+VqEA3GRQVUD19D9KwnTqJPld15m8KkJNJqz8hlve6HLAbDU7lS9tceXHJj946npjvV621Z9E05Lq8uGltmdhGJRucDPHHXFeWWtl4w8W3VzPFo9/I037w3Ji8sB+xBbGK3E8F+JLbSmj8TeIbCxQJ95X86YDuABwK8KpFS96r7rWzTPYUeRWjrfodDp9zoGsvf3Ek0UzTyMV35XYfQH/Gsm+0KW90q+8Q3M6wxQIYYowc7h2rgp7jRdOvJrKxv768tyAcKAisf55r0Twv58vg3WNJmiMZhQyAHlQpGQM+tc2GU1WvOV+1zqnN06L9mrX0ZN8P1P2e4OP4U/rXXXUJubWSDeyeYpXchwR7g1zPgIr9kulBGV8scfSuur3Iao83E/xGUtMtJrOyjhnuXupEGDI3U/WroyKcKQ1exz3uQzYwc1h6umbNj/AHSDW7Iuc1mahEJYGQjg1UZ8klIicFOLi+p8+eL9PutJ8Ty3UYZUlk8+GUeuc/mDWonxY8RLGA8NjIQOWMZBPv1rvNYg+zxsl1ZDULRuqgDcPz4NcrKPBAB8/TLi3b+6Y3/oa3xFHBY2zrxTt3OelVxGHXLFP5HI+IPFWp+KJIftxjCw58uOJcAE9/c16D4UtJ9D8HkTIRMQ1wUPUccD9KwBrngzSZRcWNnJLKvK/uzwf+BHirnhrxofEXiK5s7iIQW8kWIUzkkjrk+pB/SuzD+ww8VSoqy8jkxMqldOUvmcr4b03/hKvF8FtdyNtnZpZWHUgDcQPr0r3qC2itoUihQRxRqFRF6KB0FeAyte+D/Fayw8S2sm5M9JEPb6EcV7JpPjTQtV0sXg1CC22rmWKaQK8f4Hr+FfCcX4fFVKkJRTcPLufSZTUpKDXX9DoFI9afXEeEfEjeJvF2rzxsRZW8KR26nuNxyx9zXbV8Li8LPCVPZ1N7J/ee5TqKpHmjseN/Fr/kcIv+vVP5tVW28fvYaRa2dtYqzwRhC8j8E/QVZ+LZ/4q6D3tU/9CatvwH4C0q80CDVNTg+1SXOWRGYhFUHA4HUnFfq2FzKll2U0a1XslofK18I8VipQXc4aCDWfG+uBEDTzHgtjEcS+/YCvc9B0WDQNFt9OtzuWJfmbpvY8k/ias2lla6fAILS2it4h0SNAo/SrIr4LO8+nmdoRXLBdO/qe7gsDHDK+7A4xXz14pvG1zxnfzQDzPNn8uIDuB8o/lXrPj/xTH4e0N4YpB9vu1KRLnlR0L/h2968y8C6abvWxduuYbT5iT3bsP619JwbgJQU8XNaPRfqefnOISSprpqUdG13WfB2qP5BaIhsTW0o+R/qPX3Fe0eF/GGm+KLXNs3lXSD97bufmX3HqPeuInbQvGsc0Ckw30DMqOR8xA7j+8tcTfaZqnhnU45NzwSxndFPEcA/Q/wBK9zNshw+ZxdSnpPv/AJnn4PMp0XyT+7/I+jajngiubd4J41likG10cZDD3FcN4K+I0GsmPTtVKW+oHhH6JP8AT0b2/Ku9NflGKwmIy+tyVFZrZ/qj6unVhXhzR1R494z+HEuneZqGjI89mMs9v1eIe395f1Fck/iC/k0M6VLMZLfcGBblgB/Dn0r6MNeeeO/h9a3dpcavpUYgu4wZJYVGElA6kDs3f3r7zIuJ+drD4x67KX+Z4mNy1fxKS+RH8I9It00y61c4a5kkMCn+4oAJ/Mn9K9HHBrwbwT4uk8Lam3nB5dPn4mjXqp7OPcencV6B4g+Juj2mivJpV0t3eyjbEgUjYf7zZHGPSvLz7KMbWzByinJS2fRf8MdWCxVKNBJuzR3YYMMqQR04pswzBJ/uH+VYvgl3k8EaS8rF5Hg3szdSSSSf1rblP7mT/cb+VfJypexxPs+zt9zPT5uaHN3R84aPqR0bVor5YllaEkhWOASQR/WtDU/Gms6ojQGYQxPwY4VwW9s9TVHQNNXWPEllp8jbEuJgjEdcd/0r37TtC0nSVUWGnW0BUYDiMF/++jzX65m2e0srUYOLlJo+Tw2AeKbltY87+Hfga5S9j1rVYGgSL5reGQYZm7MR2A7V6oBijknJ5pJGSOJpJHVEUFmZjgKPU1+W5lmVXM6/tanol2Pp6GHhh4csTlfiRqy6d4Lu4w2JLvFug9c/e/QGvFrfSby+sLi7t4TLFb4Em3kjPt+FbfjvxOfE2vBbYs1lbZjgA/jPdse/b2robO6g8CeFrVr6JmluJcyqv3gSP1wK/U+HcA8Bgkqmjlqz5bM8T7Sr7mvRGf4O+JF3oWyx1QveaeMBW6yQj2/vD2/KvY7O9tdStI7uznSe3lGVdDkGvJda8MWGv2Q1bQJIy8g3GNeFc98f3W9q5rw/4m1bwfqbeTu8stie0lyFb/BvevNzrhmnik6+E0l26P8A4J04HNHH3Km34o+hDWP4i8PWHiOw+z3sfzLny5l+/GfY+nt0pfD/AIl0/wAS6eLqxkyRxJE334z6Ef171qHmvzWMq+BrXV4zifStQrQ7pngWq6NrHgvWkZmZSDmG5j+5IP8APUGu48OeLIdcQQuFhvFGWj7P7r/hXdalplnq+nyWV9CJoJOoPUH1B7H3rwzxHolz4P8AEghjnY7cTW8w4JXPGfcEYNfq+QZ/HMF7KppUX4+Z8lmeWKHvR2/I9VZjWDq/jHS9KkMPz3NwvDJH0U+5qbUNYI8DnV4sLLJCpX2ZuP0Oa4rwN4XXxVrcsdzI6WtunmSsp+ZiTgAE+vr7V9Ni8XTwtJ1qjskeFhMG60+Vlu4+JF0ci2sYYvQuxY/0rGa61/xZdiCMXF4xPEUS/IPwHA+pr2G2+H3he0YMulJKw6GZ2k/QnH6VuwwQ2sQitoo4Ih0SNQo/IV8PiuM6SVqEG356I+noZJyu8mkcJ4R+GUemSR3+tlLi5XDJbrykZ9WP8R/T613p5OakzxVe6ureytpLm6mSGGMZd3OABXwWNx+IzKrz1Xd9F/ke/SoU6EbRI9Qv7fS9PmvbuQRwQruZj/L614LqWoXXizxPJclcPcPhFJ4RB0H0A/rWp458ZSeJrsWlpuTTYWyingyt/eI/kKY2iTaD4Pmv51KXd2ViUHrHGeT+JxX6Tw1kzwVP29Ze/L8EfO5ljVVfs4bFm+8bnT7WLTdFRFgt1EfnuuS5HUgdAM1jtN4k19tqm/uw38Matt/IDFb3wr0S11PW7m7vIkmSzRTHG4yN7E4JHfABr2XcQu0HA9BwKWccTLAVnQhDma89BYPKlVh7Rux4rpPwt12/dWvfL06I9TIdz/8AfI/qa9I8PeC9I8NgPbxGa6xzcTYLfh2X8K6AUua+Fx/EGMxq5ZPlj2R7tDA0qOqV2IKRmVFLEgKOSScAVV1PVbLSLJru/uUt4V/iY9T6Adz9K8e8YfEK68QhrGwD2mndGzw8319B7VjlmUYjMZ2grR6svE4qGHV3v2L/AMQPHi6vv0jSpP8AQlP76YH/AFxHYf7P86XwN4YKR/2xeJg7T5CEe33/APCszwx4TWSManqw8mzQbkjfjfjufRf512GheIYtdOoPaqPslqRHG2Mbzg5PsOmK/X8BgqOApKhTX+b8z4rGYmpXbkef+ElLePNKx2uR/WvfT0rwnwQA/j/TP+u5P6GvdyOK/P8AjF/7VD0/U+lyhfun6mfrRxoGoH0tpP8A0E14DpGk3Gs3YtLYp5uwuNxwDgdK958RSeV4Z1Nj2tpP/QTXkPw+wPEwb0gf+lerwYv3VT1X5HLnUnGzXYxcan4c1LcjT2N0ndTtz/Qiu20T4sSxRiLW7Uy4/wCW9uACfqp/pVjUfFPh+41e50bWrby/Jbassg3KeB3HK1RuPAFjenz9L1IeS3IHEg/Ag19NjMswmPVqkbv8TyqOOq4dJvT8jO8Z+OZPEqLZ2kTwWKncQ/3pD2z6Aela/gTRGtLOTUZ0Ky3A2xg9k9fxrltQtrHw/f8A2eNhf3UR+cuuI0Ppjuf0q0PHutAf6y3x/wBchXVg8LRwVNUqSskZ4mpUxPvdyl4mXf4xvPecD+Ve8Iu1FB7ACvnprqXUtbW5lKmWeZS20YGSR2r6KI5r4bjKWtL5/oe/k8bRkn5HGfE848GMPW4jH865n4cL+4vD28xB+hro/ikceEVHrcp/I1z/AMOf+Qfdn/psv8q9bhfTL2/ORwZx/Ft6fmeiQfcqUnFV4mG0Vv6Np6Sxi6kGeflB/nXwOGwc8XX9nE+iqVY0oczM9LK6kUMkDkH2qCWN4m2uhQ+hGK7A+tVL+0W9g28BxyrV9DiOHoxpXpSvI4KePvL3loco04hhmY4x5Tg5/wB015feXuqaRrVtqOkSGK6i53BuMfToa9K1u1mt9OuRIpXCkZ7V5xrD+Q8MxfCZKsCO3r+dXkntKcZQkrWZ2zhCrHXVGg/xV8cRrmW8ZVPdUTP8qIPiz4viYSnUbgj+60MbA/pWLMVeHHXNVGjJK7SAAeRjrX0LrT7iWW0LXsdRH8UPE0kkzy6tdKJBjHlL8v09Kt6N8ZNZ09HE9nBqYRv9ZOjb/wAcH+lcY0Z2kY60xorSCUhFbGMs5JyDikq009yZ5dRXQ9Ml/aDvidv9iWsf+6zr/SoU+PlwrZfRLZ/96Zz/AErzG5HmEP14xUAQdxWirz7iWUUpHqWpfHRNS097aXQIUY4IdJyMH8qz734t22r6VBb6lp7tNCWKyRzlQM9MDHavPGRfSmhBnpUTqyluP+yILZnVQeNbCOCOGW3uJUGWb99yW7Guu0741RWEMMUMd55QTbKryK+fpzxXleyM/wAI/KmGJM/dFRF22M5ZXHud/qHxNiv7a4t5pb0wSHCJuB2jP1qhonjXS9DWR7fTlluJSSZ5hll9AB2rjjDH/cH5VKlrAw5jWoaV7szllttmd3q3jzQNS1AXC2RiGwBmKYdzjnOPWtO28UeD9c1gTXl//YdssaokUUTNjHvjvXls+nw7Nyx8+1RGxjAxyD9aajB6szeAktme82XinwZ4Qgnn8PeKPMndd7l13GQnovI4rgfG/jOPxh9haS5SW9RZDJ5Y+VQSMD8hXCQaYJrgRs7bCPWr0OkJaN5kY59Sa3c7qyMfqUoO5XWMKpB+8G5NXtF23GpiO4dVR+Dlto/OqtzhbhgDkHGarrC0krEc57GsWrqzM7HsVnpfhCw8NSR21yh1ONzMJWcN24XjqKK8fsJG0+Z0lGaKxdK+7NPqz3Glb2ynS8gZkZTwy16N4C8U3VtoV/NYqovYZUYoqZ8xW4PFRTeF5NF1W2sb6S3uPO+b902Rj3rrdI0m28D3F7rmnwhozb4aFuQGzwa25ZQ30sclrrQ7bwfr17rdiz36RpKDwEBz+NdFuP5V4snxF1s27tmG3iicuWjQd+xqCy8a6hMJ1+1yyidwWBOMfSuqnmEIpRab8zllQe57mHNKZCKp6Xci602GQo0bbRlW61aIr1Frqc92h3mEUvnGoyKMU7BzMlE3HWl83NQGgA0rIfMyff70B+etQ80ozTsHMzGVzH8QZOf9bZj8cMf8a391YFymzxvYS/37aRPyINbRFY0o7rzNaj2fkQ2Evl316merBv0q4XJNZtuoXVrlu5Rf61d3DNZYWNoNeb/MrEP3k/JEmaSmg0uea6jnuV9SOdNn/wB2nW53IW67jmotSkEem3DNnAjJ4Ge1Rpdxw6bBNI6RRMo+eRtoPFYTqU6bvJ2NoQnUVoomSRUvrjjJKrgevWp4YzHud+Xbkn09q5G88W6VY6+XW5e6meHYkNum8sQc8CtSy8TaneQRG30Fot3V7jr/AN89BXHRx1OV1BN69jqq4OatKTSN77G91E0YRm8wdhUSFLS2H9o3UFvIhKsHcZOO+PesY2PiG+J+16sYYt2UWLgqPTiopPC9jbXaXlz5l2pHly7249mrX2mIn8MbeplyUYfFK/oWLjxloVtcLADNdyPwu0bF3e5PasPxB8SYdGsoZZtPW0E5KIPJMpcj3bArqnis9LtHmitYkVAWyFA/WvB/iDquseIdSt57uxeGxYlrN2GN6jjIHvXPiYVI03Kc/uOjDypymowgWfEPxmvLwFI5CR0/eSZH/fK4FcXdavq3ivTxGbqTzfN2bYvlVwegwKxdS0gWt8ySjExAZ1HO0ntXqnw+8PJ4a0T/AISLUI1kdebKFv4nx98+wrzuWLtbVno6xTb2MzVvA1n4Vg0uxFzt1eRleYnnDHkLXoF5CnhbwURfXnlSX0bCRSpYyyEcciuf8M6bc+LPGU2o6gWkWwk3Dd/HIw5P4dqd8SLiWfWbbTLNnEFnCZJS3zAZOOK83GVZSxcIQdrbnVRfPS97YwvDWr6hppuPs9wYy6rkEAjv61vN4v1po1H2lBj+IIATXK2S+TcuCc5UVfLD0r9Ay6jCeHi5I+CzfE1aeLnGMmkdrZeP4hGq31s4fGC0WCD+FS3fj60ERFnbyPIe8nygf41wB60FfSuv6hSbucCzWvy2udrZePkz5eoW5H/TSL/Ck1XxpaiEiwiaaQj70g2qPw6muKxT3iItvM7HiplgaN7lwzSu48ps/wDCYQSWxW+smLdzEQR+RrjdanTU5z9mhMMXfcfmNXHj3qRUllp5ubqOFeN7Yz6D1rCphKFK9WWiRtDMMRUSprVs5U6KGPIpo0+XT7iO6tyY5YmDKw9a6uezMFw8fXYxFRTwBo8EVtGjCUVKPUyeJqQk4y6Esi6Z4109FnK29/GMdcMD7eork9V8FahplvJcP5UkMXJYHnH0NdFpPhwahNcSdo1AH1P/AOqtiz09pLK70q8mkdJhhC5yVHoP51w/XIKv9XnuevSpVFQ9vD4exnfBzi/1UZ/5ZR8f8CNesE189wXOr+Ctfd4G8mdMqdy5SVfp3FbrfFvXWTAs7FW/vbWP6Zr4jPeH8VjMY69GzTt1PpMFj6VOioyHfFpg3i23A7Wq5/76aux+F+sxX3hSOx3j7RZEoyd9pOVP05x+FeVoNT8Xa8WkZprmY/O5GFRf6AVLqHhnWtCvC8KTMo+5Pb55H4civcr5G8RlsMHOVpRtr5nDHHRp4l1Fsz6AmuIbeMyTypCg6tIwUD864jxJ8UdM0xWg0rGo3XTcOIkPue/0H515Wum63q0wBt726f1k3N+prodL+HV3MRJqcy2kS8lEIZ/z6CvNwXB9GnLnxEuby2RtXznS0NDEVdV8Ya8zu7XF1Mcs54VF/oBXbXUMWgaRHomnHfdTj5n7gHq5/kKQ6pYaNbHTvD1us0x4aUcrn1LfxH2rT8MaJI8rXV4WlnkOXdupr18xzGngqXsaG+2nQ5MLhZ4uftKukd/Ux4PCjxQxvDujkjwVZeCDV77ZHcxnS9bhTEnCyEYVv/iTXdm0UIAoxWPq+iw3sTK6Cvn8uzKrh5Xbun0PXxeAp4ha6NbM8p8S+EbjRWNxCWmsychwOY/r/jXV+BviSYzHpevTZThYrtu3oH/x/OtC0aXTt1hqH7+0I2rI/JUejeorkfFXg02m6+0tfNtDy0a8mP3HqtfUYnDYXOaHLL/go8SnVrYGryz/AOAz3LIIBBBBGQRWV4k1ODSPDl9d3DABYmVQf4mIwAPxNePaD8Rdc0GxWyUQ3cCDEYnBzGPQEHp7VQ1nxBrXi29jW6kMpz+6t4Vwqn2Hr7mvicLwliI4pe0a5E9+57lXNKbp3juV9C0WbXL/AOyQsEIQuWIyABSa7oU+hXy288iSF1DhlzgjOO/0rttOt4fAnhm4v7nbJfzLgLnq3ZB/M1Dr9qfGPh601bT033Ea/NEOuP4l+oNfqF18PU+T9q+a/wBk9D8Esr+B9IKEEC3Uceo61tXDrHayu7AKqMST2GDXz7o/i7XvDcbWtldGOLcSYZYwwU98A9Kl1Xx14h1qza0ur0CB+GSKMJu9iRzivzSvwpiqmLdRSXK3fz3PqoZpSVJK2tjJ03UH0vWLW/i5a3lWQD1API/EV9DabrOn6rYJeWl1HJC4zncMr7EdjXi+keBb7UtIlu5CbdyAYEcY3+pPoPSsyXwjrkchQ6bM/ug3A/iK+oznIYZmoPm5XHS/keXhMxWHbW57dqvjXw/o0bG51KJpB/yyhPmOfwHT8a8p8W/EC/8AEqta26mz07PMQPzyf75/oOPrVOy8Aa3cEb7dLVO5lYD9BzXRW+iaD4SVbjUrhbq7HKoRnn2T+prLLuGsLgZKpL3pLq/8gxWbTqrljt5FPwh4Y+yAa3qwEEMQ3wo/H/Aj7elZviS4m8U6n5ihltovliU+ncn3NaN/q194mnCuphtFOViz1929TWjaaekKD5RX1Kp+00ex87VxDhLm6nJWUup+GbrzLJsxnG+Jvuv/APX96697TSvHmm+dEfs1/GMHP3kPo3qvvS3Vkk+BgdK5+5sbrSr5byxcxSpyCO/sfUUpUnT1jsKniVUeuj7mSrav4N8QCSNjb3UX4rIvof7ymvafCfi+z8U2G+LEN3GB50BPK+49VPrXHJPp3jbSDa3Si3v4hnHdD/eX1U+lcNNa6x4S1lZUZ7a4jJMcyfdcfyIPpXzmc5JSzKnzR0mtn+jPoMBmMqL5Zbdv8j6JNeJfEjWoNX8U+XbMJIrOPyd45DNnLY9s8fhVLUfiB4l1S0NrNfCKJhhvIjEZYe5HP5Vb8J+Enu5UvtQXyrWMhkRuDJj+S15uQcPVMBVdeu1fZJHXmOYwqQ5Y7HRX+mTr8MVtdp8yKBZCPodxH5Gsv4T6vDZeIrixmYJ9tjAjJ7upyB+IJrQi8dWdz4sm0+UhbF0EccjfdL98+x6fhXM+JfCd3pV41zZRyS2Zbejx8mP2OOmPWvp8fh4Y/DToN76HjYOtLDVVKXqe7sajlljgiMk0ixoOSzsFA/E14D/wmfijyhD/AG1dYHHbd+eM1WNvr2uyAut9fk93LMP14r4ClwbWcv3lRJeR9NLN6aXuo9W134m6NpatHYudSuRxiI4jB93/AMM15hrfiTWPFV4q3Tlk3fu7aIHYD9O59zWrp3w9vpcPfypaRjkqDvbH8h+dbSX3h3wtGYdOiF7e9Cyncc+7dB9BX12X5DhMB70VeXd/oeJiszqVvdW3kV9C8M2nh+0/tjXnRGiG5YzyEPb6t7VZ1e+XxN4BuL2CMjD71UnJwrY598c1zWrSXut3Pm30pYD7kS8In0H9at+EdRTRdQl028YC0uj8pb7qt059j0r2JVXGaT0R5fNGWt7yD4aa7Do/iR4LqQRQXqCPexwFcHK59M8iva9wxnPHrXh3iLwTc2kz3GnRm4tXOdi8sntjuPesPytamQW2NQdBwI8uQPwr5bOOG1j6/t4T5W99D6DBZpGlT5Wrnu+p+KtD0dT9t1OBHH/LNW3v/wB8jJrhda+LuQ0WiWRz/wA97kYH4KP6muRsfA+tXJB+yC2U/wAUx2/p1rei8GaNo6CfWtRVyOdmdin+pownCmDoe/WfN66IVfOZy0hp6HMPJrfi7Ug0rT31x2z91B/JRXX6f4W0vwxajUtduIpJV5VeqKfQD+I1Xm8XxQRG08PWCxoOBI64X6he/wCNYclhfahci61K5e5Y/wB48L7Adq92eJo4eHLRW3bY4KEJY2sqc5Wv95Y13XLvxU5t7fdBYr0U9X9z/hW38OYPs2iatCfvrL/7JWfBbxwqNigU/wAL61HpnieazuGCQXmArHoH7Z+tceGxTnXUps97McrjQwlqa2MnwTOlt480t5WCr523J9SCB+pr3omvC/Ffhe50q/ku4I2ezkbcrr/yzPofT2NFr8QvE1nbrEmoCVVGAZY1c/n1rzM/yKtmFSNWi1oranFl+Op0YOMj1jxlPFb+DdTeVwoaBkXPcngCvLPh1GX8SuQOFgbP5isrUdb13xRcRxXVxNdkH5IkXCg/7o/nXYaDbw+DdHlubxlOoXHCxA5I9B/U16GR5a8qoNVZXbd2YY+v9cmo01voc14o0oXfiTUJgespH5AD+la/w1s2tZNSlZiQpVAM8dzVZ3aVmkflmJJPqTWv4GdG/tOHID71b8MYrTCVebEXPQzTCqlglZaqxyug28ereN7SK5XzEnusup/iGSSP0r2o6JpQ6abZ4/64r/hXiGk339geLYLueNnFpOd6Dr3Br01vif4bA/1tz/34NeBxLQxtWvB4dSat073Jy2dKNN89rnRJo2lqwYabaAjkEQrx+lX91cX/AMLQ8O/89Lr/AL8H/Gnr8TvDZ4864H1hNfI1MtzCp8dOT9bnrRxFCO0kQfFNv+KXgX1uV/8AQTWF8Plc6NeCPiRpgF+u2q/j3xjYa/a21pp/mOiP5ju67ecYAA/Gtb4cWskWmRu/AnuNy59OB/jX6Tw5h6mGwSjVjZ6uzPls4nGrU919j1PRNGW20yJbzbc3BGWdhn8BW0iLGgRFCqOgFNhA2DFSFTWnLFNtKxpBNRUb3I36im4ps8qQgGRguTgZOMn0pQdy59aGyjm/FuiRappklzLNLG9ojSIEPDEDoa8j1ZtxROCvOAa9t8RTLb+GtQdzgeUV/E8CvnHxdcsJbUA7flYnn3rmqXckj0cJUVKEp2uaSKxyp5FRynyJEHOc5xXK232q4kxCkkmP7ua2oLAAbrqaTP8AdGankbOxZmv5TakeMxcEA1nSjcdueM04R2ezGPzJoSKzzgZ/76qlSkR/acVvEj2/Lz64qF4yOgrQSzsm53Nx6tT/ALPpwIBfPr85o9lJFxzWPYxzSGtr7HpTfxkf8DNQy6faM2IST/wOpcWbf2nB9DMFBrVXS7OOPdPM4+jgUsWm2dwD5LTsfUkY/lU7B/aEH0MnFOBKmtdfDpY/6x1FOPhyQ/dn/E0WIeOh2M1JMjk1Xmb5s9a0ZPD14p+WZG9qpz6VqER5VT7ihIX1yBFHepbsCRlugxV+6vltrHznXdnjFYdxFLwGdAynPAo8i4vAI5pvkHZRzVqLOWpi4tMkSczP5gT5e5q8zKjo4X5W560yK28qGSIqVwMjIwSKryXaQwL5kZLbsdf6UdThvpcbewSNJNKP9WuCefWiq95cCcIqghgeRjt6GiiwOtI9H0MrdanBPJKWbOcda9B1wCTwnfA5AMXNeW+CbmSd/NlGHaQ8Y4r0/UnMnhe9H/TFv5VPLyxsRHY82020sby82PfLb2zAHMgI3H0rb0N9IstcIupBKsTYUKRtYDpXLwwJPNax3TlLUMEZ06qp6muy0b4e6bq93MiXkSW6cRTq2Hkz0OOlY04OTSha5hKSW56TY+J1YtPLbW8WmKoxJ5o3Z9MCugR2IDq7ojDIDDcK4DTvhGbO4jkl1eZo1IbYFGDzXpESCONUBJCjGTXtUVVS/ebnNJx+yQ+YwHRZP9w8/lSC6hzhmKH0YYqw8Mb/AHkBNRm0UjhiPY8it1dbkS5XsOXa4ypB+hp22qjWJXlMA/7J2mmFruI4yxA/vDP61oZ3L22gDmqgvpFXMkWcf3TVS/162sIjdTNshRTuz1zQMZqYK+JtHfpkyJ+Y/wDrVtEBTzXkms+NIdYvIbiUSxR2zloBCcMx6c1jeJPiT4gW2Fva+XaRSx7g6nc4HuT3rlcnCT8zuVHminI9ljcHXXAB2mHk4461DdXsenXDIskkzNysIjLH86868IfEpbnSkimhlfUIYdhHaVuxz71u+C7n/hMraZtcupBdxSYSBJto2+mBXzmDx+NqVqlL2aWu7Z6lTBUfZqo22kjTh8YIt15WoKloGztEbeaxI7EL0rQ/ty8uY8adpFxKTx5lwfKX6+ta9rptlYx7La0hiHqEGfzqfBJr3FQqz/iT+7Q8uVanF/u4ffqc62neJL+MrNqdvYIc/LBHvYfiapaF4TsSjxaw82oX9u5Dec52kdmVemMV2FUr63KTR3yZzGNsmO6f/W601g6MXzWu/PUTxVWS5bmfqfh+B7RDp8MVrcQuskbIgHIPQ+x6VrQS+dCr4we4PY9xUgO5CpOSRkEd/eo8eVMkn/LO4wG9n/8Ar10aQd0Y6zVmSUpVXQowypGCDTyhB5pNtamBlSsPOj0m4P7qTJ3t0aMDOPrXBoU8e/EsIq40zTl2qB0IH+J/lWv8RtWSCBbMPtaNfNYqeQegH86zvClxceHfCkxtbRTqV8N/mvysSn7u78OcV42IqqpW9j0Wr/yPVw9Jxp+0W70RyDeG7W++IWoTfZmGjWlwRKV5aTHJUV3um2ln43sPOjikgsDKlnHGTjy0Byyj3OOtZWu6jLYeHLqDRXQy25DXV0oBBaTg4HrVvwZohl8IaNPp+oTwTLeGS5TdlZCM9u1cdOrClUb6JNnVVhKcFHrsdLa6HYeDNH1CSGQmEO8m9+o9vwrjPHcthLoNhqVpKlwuoBYgV7KMsc/jXZ+ONObWvDt3pUV4bUmPLSensfrXjeg6Bqk9wdMu2mjt7aCS5RSMrwDyvsa8+hTlLmxEl8b0+R1qUbxpp6xKyRMW8wKSpwue2fSp8EcVPY3AW3aBvunEmPfpUchBY4r9Eyx/7OkfA59Hlxkn6DQKdTR1p/avTPBTIzStITFspDnNBFJji7MhDtGd6orledrdD7V1miyWl/ZreW9oIGyUYFcFSOo965cKBUravqQt47LTXWzij5MpUM7nqeDwBXynEeX18bTjHD35uutlbzPpcixlLDTk61rfjfyNPxHLplg26SOWS8n/ANXHEeWPqewHvWUE8yJdwAJHIFXri7k1COE3cCpcRAguv3WHqPT6VH5Y7VvkOFr4bCqOIbcuz6W7Geb4ilWrt0Urd11NjwdaL5N6D1JX+tT6ppO4lkJVhyCO1P8ABx/025iJ+8gYfgf/AK9dHNbgkjqDXz+cJwxkn6H0+UNSwkV6nmmpyx7BBq+ni6QdJFTP6dR+FYrR+DkOTaMW/u7JK9UutLikX5kBrl9R0vTopy0k0UKJ9/1z6YrWlm9dLlaTHLK6UpXi2vQ5xdbMdubbw/pBi3DHmsmxR746n8agsbjxVZgRPNHdDqPOXJH4itK/8RWtqhisYAi9PMcZJ+gqCx1hreJDIZm3NwojBJz6k03jMTUlzKVjb+zqFKFpq/qT/wBpeIHATybaNz3wx/maBoeq6oQNRvJZIz/yyT5E/IVWuNVuTqTvFcSNEpJChMZ44HPTmqV1rniGS3CQ4iz95lfDZ9qU6uIqK0pmEKVCm7xgd5o3hWCBR+6CqvQCuqgs4oLfAQCvJrHxLr9rbRxi5eZsfMZCCQa0IPGmtRzRx3YBhbBMmeV/CvMqYd8r6s74V1dI9FkUKSKrOivnviuYTxNb3LfvtRkjHsG/wqKx1LTonmQ6i8UZkLA/Od2e9eYqFR7RZ2e0Rt3tgk8RG0Vys7XOgyExr5tvnJTPT6VtHWNLIwdZcAf7Df4Vn3LaHdsWbV5H9trA/wAq78LDFUZ89N2ObEKjWjyTVzBuD4YvZPOutOkjkbk7UYZ/75qBvEujaIph0nS3Mh/jZdg/Enk1ttb6Cq5bU3HsEOf5VTudO8M3Db21JycY/wBW5/pX0NLMsQ3aqkl5HkVMup29xv5nOyi91y5FzqEm4D7iD7qD2FS2Vxf+HZ2lsCGiY5eFvut7+xrTlhsIbdEtdSLFeMGNl4/EUlu0CLiafzcHOf8AIru/tGhbZ3OVZTiJO/OrdhZPF2i34zquhsZB1YIr/rwaavifw9aEPYaA5k7HylXH4nNXorPRrtGaaQIzMSAM4xWTr2mQW8cTaVeqXyd6MuePripWYxbtdlTyypBX0+9kGoeItd1WVJIpjYRocqkRySf9o96lj8SeI412iW3kI7tFz+lULaDUcEyXKjPbb/8AWqC4/tqGZktQZo88uEB5rVYylvqcH1aveySsar6r4kvAVe98pD1EKBT+fWorXQ98/mSbpHPJZzkn8an8OtK13u1m4eGFVzjCgMfTNdlbSaEYYySd+35tshIJ/KqWNoRd2mxPB4iasmkY9ppyxKABir6xALitGO50IsiM8ibjgsxOB+OKxdfu7KynDaZrFvIrsMpuD49a6P7Uorozm/siu+qJQYzcGHI8xV3EY7VHNZiX7w4q5peq+GXgUXOqqLsk7kBxx27VqrdeGhGW+0B/bceaX9p0ralf2VVvocHf6M8cq3Nq7QzxnKOvBFOTxi3kfZNb0v7So48xFDA++0/0rrp7nw/NCwF3BbuR8vJbH1rldfh00ADTNQ3yAAncSQx7gccVzPG027x0O2GAqpWlqMi8SeHrV/MtNGbzewEKr+p6VWvtb1LXswBRaWx+8kZyW+rU2CCwwGuZfNbHRWx/St/TLjwvDCFmtrlJD1dG3g/hSWYU3rK5rPLKyXutfecjcaErRcLnAqWz8Qa1oqeVHJ9oiXgLJ1A9M12Eo0KacJDf7IHU5YwuGU/Q1Vu9H0CR1KangA5J2tUyzCi3eKaIhl+IWk2mZ0XjVRh30Ied3IK/zxRceONWnGy20+KEersXx+AxVjVbXTbdI5LK7WZi2GXYeB681EY9N2f8fwz3xGTUf2jDrc1WWVGrq34mJctrGrt/p17I0f8AzzT5V/IVfsNFSJR8o4rT0q80q33i4i+0MzZyScKPpW4moeGmsZJC7RXAb93EFJB+tb0swoJ6pmFfLMS18Ssc5Jp4Mh7cCs7VNHWWEnrxwa3NQn067uBJ9okjAGNsaMBUv2vQxZFN8xkIx86sR+QrmxGJVST7HDTyzERkpJnH2es65oyCGKQXEK9Elydv0PWtVfHmriH5dOgVjxuZ2P6VX1OCya4WG1nljjk5NxIjfJ7Be9Edjo6wsbi7uJZRjYyRuqn61gsXOCsmenHBVJP37Edz4g8SakdpuxbIe0Cbf161Vi0ZpJPNuHeVz1Z2yTW/E/hiKNPmupZMcnDDFSS3uiDmOC/YjsM4/WtNJq85HJVoYhNxh+BQgsUgXoBVyNQO2R3pkGqacFbz9JvXGeCGHT86jTU9J8whtM1HBPGG/wDr1DnD4TFZdiIyU09R89uI8bTwwyKwNT04zbnXqORXoFh4j0ZLVYzpNxIF4XfEhOPqTzTbnV9IuYJVi8PSK5B2vmMYPrya4XCKd0z72jmUnSUKsbu2pxOl+OdQ0lRa38BvbcDAJOHA9Perv/CV+Ep8vLoZWQ848lf6GtCc6Yba3ddCd54uZThGVzjvzXP3Omw3jLJHaNC5GHAwOc9gOMYrshjqkFa9zxp4GjWnzRXLc0G8a20UZi0XRvKZuA7qEA/AcmqcNvdXc5u72UyzN3Pb2HpUNt/xLZcXEJkX0YbT+dbtvc2N1GfJl8pgM+XLwfwPQ1hXxNSruz28DgaGGd+pTnh8s4BzWRa6rL4f10XiKWjYbZEHdf8AGt+VSRnrWbead9pj+Ycdq4qNaUZ83Y9TF4eNak4PZmtdaXo3jBje2V2I7lgN5XHP+8p7+9Uv+FdSH/mJxf8Afs/41zs2hvBl45GU+xxUMGlXs8hxNLtHU7zX0FHMOdqPLdnxeIyuph4ufPaKOlPw6kzxqcJ/4AaT/hXc/bUIj/wA1iDQpx/y1l/76NPTSbqNwRczj6Oa9Dnn/KeL7aP8/wCB0Vp4Gs7J/P1O+DxLztUbAfqTWudRju5I4LNQltEAFwMA46Y9q5u20qRypmkeTH99ia6C0txAuAMV00ot6tHn4mvfS9zbtNY1DTyfs11Im7qCcj9a09O8Y39luE2LpWOcSE5H0Nc4Mk5zTwuetaToU5LVHNTxNWL92Rsap4pu9SvbaUxxJHbyCRY8ZBI6ZNX28eXHlYWxjD+pckflXLTW0sQSVkKrJ90nvSAVzxw1CavHU6pYzEQdmzpx4nnuPDt/HeIkzOjbW6bcivFfFFtI95afIZFCkkDuM16BdTiCxl3PtUryayprSG5hAdiGx8pzXjZhTjTqLkPp8pqurh5OprqYVr4hTT7dYo9HWJAOzEZqY+Lkb72m/wDj/wD9atb+yo5GQyFJyFxgjgVHcaLYBCJDAmey5BrynUsetGFJ9DN/4SqD+LSVP/Ah/hTT4lsmGRo4z9RVn/hHbe7cyLMkMfQAE81LF4asQ3JmceoPX6UlVfQbp0uxn/8ACQ2BGG0o5PowqlqN9Y3lqyQWDwyHo27pXSP4aseNttc49c1SuNDhiJK2c6qO5atIuctjOX1ePxJnIxRyJMrOSUB5ANdFaa1p1quBZSZ7sSCajFjG7ELCxx71rWHhqxuod0zTxN+GKJKa1Y4PDS2uUp9Y0S6IM9pOxHTgcVah8RaHCm1bO4A9sD+tR32jaLZqcXU8rD+FcfzrBnn01D+7Wc4/vYqLyNFHDvudHJ4o0j+G3ux/wKqknii0wRHHdL6ZwawUkMz7YLRm9Ca1rfw3eXcRcWxUhckE4z9KTm47jlRotaDX8SuTiIyZ9WUCqFxqV1Of3sz4PYcCte30K1eYxSyPG6j5s9jUz+GbQqSbwjHbGah4uMdGYrD031MS1/s7cDdXD/RVP862INW0e0GLfKe/l81Qm0W3jb5blmHrtqs+nQICftOAPVapYhS2ZTw1PuX7/UbfUJYzBKd4GD8uPcVSNjHNeRuJHZkG9i64G70qEW0S/OlyrFecYIrQtXWYAhdpOAST1rWMuYwq01DS9zK1CKS3vxMJfJWblivOKKuaokUziIgsE4UL6+9FVfucjjqdxF4cvPDOpQWk7MytyhOOn4V6DDZ/b9JlsjMkLXEZj3v0XPc1xeoatc6trNnJOio8Y2jaCM16bpvlx+CpbhlRyrFmA+9gU46pXNGraI8Q1bwtrHh/UltZZ47hJG2rNAwdMep9Kngt9Ri1I6aL6FQDkTAkDNd/Hr/hu5JWbZGT/fTH61MdI8PajH+5lhJPTa4NR7OnvEydORJ4R8ZatbWstteWc+pR2/yiaHmvToHM1vHLtKb1DbT1Fec2OnXulWUltpl8IY5Ovyg1r6RrWp6RaeRexNqAHR1YBsfQ130anLpJnPOk+h2gFLiuei8a6dnbcQ3Nsf8AbjJH5itW11vTLsDyb2Fie27BrsUk9mYOLW6LeKUCnAowyrBh7HNKMVRNhjRI/VBXH62tvq+pyW86B7S0OCv95/8A61djISkLv/dUmvObeVotIlndsPJ5k7EnqeaxnNx2N6cU3cxZ/C41NLrVbAKnllkhiA4Kjgn61gtoH9sWlzF8qSxaez8jOCGr0/wxFav4ItN7LveIudrc81zmh6eIteuonYmOfTZMe3NYzinOLZvGb5JIwdS8FJ4a0uPU7SY7iIcqR3JA/rWvdaT5UUOt6fCYNSs5d0yBuGYcn8CK6Px3arH4DRsnC+T+jLVu/C28sdzGisjRqs6DqV/vfUdaitTjTaqwRVCpKd6cnubela5b6ppcF6FZFmXPrg9xWgk0En3ZF/E1y3hGFYF1HTDEZI7affGynGUcbgR+tdA1lA33XZD6OM11xkpK6OOUXGTTLyx985p2wbSDgg8GqUdpKg+R8j/ZYilzdRZ5cj3UGmA21QRyPZPn5PniPqvp+FWUhWS3e1l69Af5Gs+8uJ9qTRojTQnco5BI7j8RV1LpJwkgRgsq5BHOKm19Cr9RbUvIjRyf62I7W9/Q/jVLXNVj0ey3KplupTsgiHJdv8KfeanBpw+2zOF2Da4PHmDtj3zXHXHiFIvtmsXa7NSbMNrbsf8Aj3T+8R6muOtiPYwab2OinQ9pJS6HLyWs/iTxJFZTS5LPuuJCeB6/4VueNruK2jcaVCscNqFjmbOAcjA+pqXwfaWo02aeUedf3j7YhjOwDqx9qyfijdLY2NtpcBJ5Mrkjlzjqa8SlCX1WdaW8v6R6cppVoxj0KOi2kn/Cpte1GTpPcpjPorAV2vgDT5dL8MrNctgMWmCn+EEVZs/DqyfC+z0lsIpSOSXjryGP503xfdf2F4MlEakl1CED+EHiuHM4Om6dOO7RphZqfNJ9y5d2g1yGCzEgeG8zLcuh5Cdlz71yulRyr4s1yzkZ2TTbB7eEv12Y4579a6Hwfo02hW0bCR52vYxJJuPCHso+gqhpG658UeLLlkAD27ouP9kYP619DOmoUIR7WOPDzUsRJnmLIAiuP4lFMxSRN/owpwwRX1OWu9BM+Q4h0x0l6CY5p3ajHPFbWn+H5J0ElyTEp6KPvH/CtMbj8PgaftK8rI8rCYKtjJ8lGNzGfytsapuL4JfPT2xSBWb7qk/QV1/9lWFnA8i26tsUkluTxXM6V4pitrt4711jSZ8RkKAFz2r5yPEvtaU6mFpOSj3dj6CeRqnUhCvUUXLsU3VlPKsPqKt2tsPLDnvW74jmI8NXUsEqKxUBH6jJIFZYTZAFJ6CuzJ85eaQlJw5eVnNmOUrL3G0ua5E45xTQOKSOQTjcmSOnSnMkoXcInI74Fe3OrCnHmkzzadGpWly01dl7Q7n7JrMEhOFY7G+hrrNW1ex0lM3VwiOeidWP4VwGvwvp4iNvfQiF1+aTfhgfTH+Fcv8A2zHHcMLYy3943WQt/MnpXx2aShiqylDofd5ThZ4Sjas9+h2WtfEGVkMVjELZTx5kvL/gO1cZe3cFzbDDM0+/c05Ys7eox0Fa2meENW8SXkKyrHbpKNweXMcePqeW/CvS9E+F1toDpdfYrXxA4AzHKxjCH1Ucq341x0qFtj0qmJjHSKPK9D0nW9anCaPpDzp0MzD5R9WPFdfe/DPXrHRTdzSWZn/hhUl2LY9egr1pPE2kWsaW1wy6fKvAtyACv0C8VHHr2i6xfrFa36TvaHfIi9s8V1zdCjT55SOB+2qz1ieBeFrPUde1WDTbeJVaQ5kbZnYvcnNehah8Kbaz064vX1W5xbxtKQI15wM12nhTwhbeHrnUbxApkvpi6kD7iZyFpfiDdSWXgLVHgieWaWLyUVFyctx0/GvTnCjy3jE8qlKu5WnLqeU6l4MOm6DpWrx3U832po/NUooEYYetdVZeHdIt0DXWnQ3wfHM2cge2Kt+L4/sXw4sYMnKm3Uj8qtXERj0OymHO8V83n0ZUsK5UXZqx7GCnzztPUksvDvhC9OyLw5A0o5KBiD/Or7+BfCynL6DCn/fRH6GtDw1pX2S0N3MuJphwD/CtbJPNdeS067wyniXdvb0OXG1IqpanpY5T/hA/CMx2LpVszegY5/nQPhr4THXRIc/7zf41D8RbN20eC/ty0c1rKMsh2naeOo98VxNt4x8QWWBHfPKB/BKN4P8AWt8RjqeGq+znA6cNgauJpe0hM7s/DvwqDj+xYMfVv8ab/wAK68KHro0X4O/+NbOitqlzo8E+o+VFcyLuKKhwoPTv1rO8T65eeHZtPunEbWMjmKcheQT0+nf8q7pSpqnzuJwQhUnV9kpanPX/AIa8Haf4hi0270KMRTxBo5PNkyTkg857VrD4YeEHUMulsAf+m7/40vjKwg8QeEo9Stzveybz0dD1T+Iflz+Fbvh7UINS0WCSIgYQKRnoa5IuKrWe0tjunFuhdaSjozj9P8JeGtRstQgt9HEV5aF0jXz3O4jIGefUV5tdafC+g3EkNvMNRsGIvI5D8q89q9i0wRWXjjVIAEUyyBw3cFhn8smvIbjXX1bxXft4njcJCXhdLZdm1lbGT69O9ZU+V3hLdMjFSnHlnB6NHHjUr6Y7ooMQg4BAzXS2EVvqGk/IkwvN3JP3cen1rqdU0ez1DQ5rrwoEvvOePzE6OgAxwKwrs63FocNn9ilVbZmnkHlYMfbr3rGtTlTdo6nNGtJ7slv/AAfHb6TaXi/6UJ25XDbh68VqW/hm0sfEFmHs3NhJtDRzOY8k+netP4deItQubhrV1SWI/L+/BG0jrj3rqNRtvCut6vPZy3edRVcBdxBU+1dFOmpw51v5mbqSTs2UNX0jwho9wI7rTW2uMqVnfH0PNcHqeg+GpLmeWxi3QMcjn5oD/wCzL/KmeKLXXdILwXhae1Uny3zk4rz9dbuINQHl5OTjae9cNSvOUnFRsbRbS3NeSwttOuX+0KCc8Mh25H4VJLqViFCxeaRjGHlJxU1xeQNp7WWoW8aNKQ6ODh0P+Fcfegwu+x96g8EVzRUpvc1UpHW6cbe7uvnQeWOuTUmr6lp4PlWMCjbwTmsHT7W6lsB5chV5WwFwenrXo+nfDLSR4dXU7nVnjMKlpg2MPx0XvThCcpNKRMpSRo/D/wAE2ms2C6lrNhAtvJjyIxndJ7nnpXZXfhjwNpilrnTrOLbwSWOc+nXk14rb+NNW0+DyLW6mgCAovsvt6Vf0DTtY16/We8N5JGTkOpGfwJPFejSxKsoRjdmMufds9gtfCHhS8iEq6Fbqjfd3ggt+Gakk+HnhN+uhWv6/41Y8PaTZaZCrN8soH3p7jzH/AJ1vLNbyEhJo3I6hWzj8q9aPI1qkc7dTfU5lPh54UX/mCW+Px/xp4+H/AIUAx/Ydr+IP+NdGXTOBk/QGkLNg7YnbHb1rTkh2F7Sfc51fAfhZTxodp/3yf8aVvAfhduuh2v5H/GsjUfinpVjPLb/Y7tp4mKMjKEwR61Tt/ihJqN/bWWn6YhmuJFjXe5IGT14FJqn2OZ46KdnI574iaENJie60zRIreytxhnwfmJ/pXnSprEs4igt0unKhyIAGABr6sm06O7hMFy4lDDlcDH5VwviHwWt/4gtTZ6qLHT7cH7TFAwVm9uOa5KuHhJ3R3xqzitzy3R/DuuXVzGbnShHCGG8zlVBHfrzXomoeH/B0eksBp0LXQXhIGbJP1HFSX3h5PCqw2329rwzbmQyffC9s+vXrVC6uBb2cs/A2KSPrXyGJzSvha8qKij6zDZdQrUVWlJs4ee88P6DrCf2lopeFQcxbz82e+faqPijXvDF5HCug2RtXPMkjE4HtiqWqWl/dTG41KXz92c4OdoPcVoeCrDwdPqTw6lckLxtE3ygn0r26VVzjuj5ya968WzJFjfR6KupGeB4pciNVcb8j/ZrKsZdSubsZkEYzwSorufFmhW1p4zjh8Iw+cqRi4IU7lQ9T+FclAL/U9UbyozPdzMfkRcck88dhXTyLqerlfLUk/a6pG7Domvau9haaK5lluGYtKyLsCjqenAzXQ6P4X8R2l3PaapYW8xiUsZJ4R5bAehHXNenfDnwrL4a8K28d64e7fLE/3QTnArS8QwGSeEZ+Uqcj8a5MFeti/YS2ROY4lUYSqQijzqHQ7c+Go9U1DwzCzy3Ija2tmZCse08g56k81y3ijRtO06S3m023vrSOQHMV2v3T7N3r1TXNS1rR9Bkm0W2tZJIxuZrgFhGo6kKOpryzx/pmqQQ6drmreIn1JrkMUTGI0G3Pyjp3r0MXRVOrypaMwwNb2uFc5brqc9FqUFzFhijq3Y96p3Fnbud1uxgb06r+Xat7wFqOhaZb6bcSaL/bWqNJPEsUg/dJkAhsnjjn86m1bQmvbu4vR5Fi8rZW3gX90ntULDScXJMFjIwkotbnKJNd6fyyiWP0PK//AFqvRala3SKG/wBHb+6x4P40+ey1KxYxy2cm3p5gGVNUprGOUZ4ic9wMg/hXJKLW6PUp4rTR3NRNPe6G0DK9S2OMVL9mjiARFwBWZDO+lwqsMko+UlmX5kLemO3FT22vW84H2obP+micj8RXt5ZVoUfj3Z85nlPF41fuvhXRblwwLjpTfswJHFWomjmQNFIsi9ipzUssSoqsOmOa+jcoSV1sfDOFSDtJWYyKEKBgVZVFCEkfSmRD9anIymKrS2gle+pY0W1h1bT3JfyrqBykgHIPoce4q9a6M6XJ+0bWjXkYP3qztDtJ4tb+0QHETIUnB6Efw/jmuozX5hnObY3A4ipho1Lxf3q59/luAwuKowruFmvudjD8RviW2XoAp4/KslRkV099ZQ3qjzRyvRh1Fc7cwQ20jKlykxX+FDlh9RXt8NZnRqYeOGu+dHlZ3gaqrOuvhZDebTpVxuAPyHrWVKiExshL4XkPxzV/Up1TRLiQkhRGTXM6n9scQ/ZZxECuTkc115xe65XY9DIoqWGmn3N0XREePs6Af7LYqFr21gUvIqKfdwTXLnS9RuT+8v3b8TUlvoDi4QXDh0PXHWvm1JR1lO/yPd5VsjUl8WadG2Et3lYd88VBJ4tztxp+Aeh3Gr8OjWEQG2BSR61LNbRCAgIAB0wOlJY2CdkhOl3KEPiSYNvWK6HsBkVp2Oqz6hHKGtlbykLsbpwgI9BXIanBqNurOl3IYs/3ulT6JpEWqgvLdPKV+8pJxXZzxUedvQzt0SK//CT3KSyi2tYkDMTjGcUi32tai23zHVe4AwBXWQaNYWkZZlUcdF4z+NSIbWGLENuoY9SeayljYdBqnbc5FLaAS7by+ye4HIFbVnYaCFB+1IzehOKlnsLWdsvCuT3AxVOTQrU8rvX8ay+sxlu2aJLobsNpZqB5KoR2KmknmWyAkF39n9Cxzn8K5ttDKn93clf0pjaRe7gRKJdvTc2f50+eD+0Q43FkmmmupJIWlmd26qvWtC20rXLkDERiU93qCG+1uxI8uNMD/pmKvR+MtTgH7/Tlk9wCKbV/hsyFS7mhb+F74Y8+6hI7gA1PeaXptpJBFeJEsUgO5wTnIrN/4T9APnsJFPsc1gar4gk1rW7dSXht0GB6gnvWcaNSUtdDVOEbI1tQGhW5ItbRpPdpMCuZ06+iS6VnYIu8j1xXU23h/TrxGU6mcsMc15/eWkljfTWrHLxuVyOQfeu7Cpaq92Z42Dgk0tDoJAk0rSMBkk8g9aKdZpttY1kx06miulo89M9V8ZaWmk6xp5TgPmul0pfPtGiB++uCB3qj8UGRr7SXK4YbufUcVp+HApeLJ44zTWw3ucpqPgmVGJQEjNZQ8MTpuO/YV6Dua9L8XaldWs0Vto1ul5KctITyEHpj1rO0r7TqFs0l5Zm2mVtrKRjP51koLoaOfQ4ZBqll9y4nTHo5q1H4k1y1HMvmgdpEz/Ku1n0qNv4RVWbRYiPuCjla2YrrsYVv48uEA+1WCP6lGIP61OfGmhXDYubKSJvUoD/Kprjw/G38NZlx4XUnhcE1V5oVos6Cw1nQpwPsuqNbv6eayfoa2odR1OIZtNXE6joJAHB/EV5tN4ZcDhm/Kq39jX9uS0E0kZH9wlatV5oh0Ys9gXxHrIhaO4tLeZWUrlGKn8jXgV0dTa4kinuJiY3ZCjyHC89K6aDUfENmRi8lIHZvmrltU1oHXLiGcj7RId8mRtBPtXRTxLejMZYeJfQSnw8kkEphlgJRyJCCT2qgNb1a1uSTqM6sI9uUfkKeopkVxu3lwAp6jP61Hqdr9n1AJvRw8YYFGyMGvbw/LOG+p4+KU4VLWsi7P428QXtv9gl1Saa2YqAkgHYjFa9x498T2rjzbnLbcYaIciuUObi/iYoqcqMKMA4rfv8AT7i8vIooD9omY+WsY5bPpiubExUWlY9HAL2kJvsetfCLxEdc0uU3IC3SnyycYyByP516OR2IB+tcZ4V8HP4f8G29opUahGftDMP756r9McVP4g1VtO0RNah1HYQRugcjB55H1rz4P2EnTe26/VGlV+1XtFv1/wAzqxEo6ZX6GlO8D7wP1rl9B8dWWuag1qoMRCgqz8bj6CuqwfbiuqMlJXTOV3RE0g6On6ZrMaezs7po5JUijf8AeIS2Np/iH9a1pIRLGyODtYYODj9a8u8XeFLPWrhdK0ZCJVYtNcvKzlOOg55qK0+SN1uXTjzOz2NTVL3RtenefUbiVtMtSfIijRmMj/3yQOg7Vg6NYWOuSNqE07GKJisq4y0hX7oPpkYra8GaNayaBPp9xc3ky2o8qV2kKQ4xzjHWs600qOfUDd6Urw6BbSeTJBCxVp8clvcA14WNh7flpxfvPV/8E9TDS9mnN/CbOleJPC2lvNJcXX2e7kOGjWJiI1/ujArkvGF3YeI/E9vLHOxshsXdsOSAcnjrXqMGq6TsCBLbbsLISowQB09q4/4Z2sN74x1TWJIU2AMUGOBk9h9BRiITiqeH59327DoyjJyq2Opl8QaRcW9vFa6hD5asNwbK9BwOa8u1/wCKel69qGpeH3At7ZpPKW9dsr8p6gDscV6vNbw3kcrzQRlbp+VKjBHT+VeNap8ObCP4m6lYaHaI0VvZRzCGZsosjk56+wripS+tVamIqdNEayXslGlDqei2vxL8JRaRbW/9tW7SxBVJAOD79K4c+PtM0i7vBa39oZWhkj3qSUnLtnPPQ4NXbKe0u9Pk0G58BWzTQ/KjxPHglT2781xfxUudPmk0yKHwnLodxBKTIssQRZV44yOteqpKrSUebY40pU6vNYmYRpYQSQyrcCQnBiBYADvms467bKrbSzFewFX7ixgs9NtxCPL8wlmEbEKQR/KmW1qtzLFbKigOwXGK+mwTnDDc17JXPmM0lCti/fjeTsanh7U9PaL7VKrmQnCq0bce/St+TX7RcDLE+gU/4VdjQQQpHGMKgCgD0qGG5gu5JFjlV3iO1wDypr8kzHHyzGvKrNNpfgj77BYOGCoqnDQpahqyS2EscKszSoVHB6kV57eWF2sse+ylkQtzhCQK9Rlgjl27xnawYc9xQ4XBJ6Vpgc6eBg4Uo3T3uZ4vKoYySnUex5LrMt1a29rZBpoIpZ0bDgheDmugGrs1x5U+Wmmc7Ejibhe2eK2vE0EU9jZTKoby7uJwf+BYrn/iZPqcdrbzQXbwgFk2xHAYZzya+uy3MpV4utBKL2Z5GIy2nSSpSbkl3Lb+IdL06aSGYy/aNn+q24Kn1rJvfFM0kG2AiGMDklssfqelcx4Q0W98X+K7fTYmCXM4JMkh+UKByTXvGh/CbTNOg89cajcK2UFwg8tgBz8v8q6X7StLVnTH2WHh7qseW6H4F8Q+NJFuIopEsiebiY4THqO5/CvRtL+Glr4XkcmKHVJjhIy4Kjce+32rr3ivLCyjFvAsCTRlfLjfhSOmPSq1m93qIjv1S4gVBsSJRlm9WJrZUYJWtqc8sRUet9CSygvLMx/2g9veXmPK2yDgew7AVyusa7fL4hnhtHksYIx5Iggkz50h64PYfStpptV0fRtQubu0mkUqQjyEcEnANQeE7KMWx1GdY2kQgruGceppSjF2jYKc3G809TGn00XFwsAVrVirefJGfmLAZxuPNYXgbQPs2q6hfQNM7xDy1Dtw7t0/KvS8INCa5dVZ5JJCPXkmqkNvFYR2sdvEsal98mP4m21y1aMZqNOPXf0OuniZ3lKb2/M7PRNRe905VuohBdxALJGOnsR7Grc6GaFkAwD3rndPvAdatpQcCQGJ/Q9xXSiSN2ZUcMVOGAPSvXg0lY8epvc81+IsjW+lQR/aC5muY0MbDpg5/pXXWFgL/TNNWTAjjO5h6+grkPiggl1PSI47WRCbgM85HynA4GfWuv0Z3awj809gOBjFc1ahDEN06i0NIVJU480To3YEYHb0qI1CCoHDHHrml3YPEn512JWVkc7dyprtp9u0O8t8ZLxHH1xkV514G0H+1dU+1zpm2tSCQRwz9h+FepZJGDg1T0vTo9IsVtYEG0EsSD1JOa4q+DjWrQqS6Hfh8a6FGdOO7L5Y96pavpcGt6Pc6fcgGOdNuT/Ceob8Dg1V1+51W20l7jSYVluYWDmNhkug+8B7/wCFVfDfjCy8RWu8AW8y8OhPANbTqRUuSXUxp0Zyh7WHT7zl/DPiIaeZdB1RdqRlreRfRehP4fyrO8NQXWleJr7w9d3TLCd8BA46j5XU/kaufE7w8bS8g8S2oI+ZUuAvZv4W/Hp+XrXN6trTajqGmXkcTJPHEEeYHiQKflz7gHH0Arxq0XD3H02PbotVVzd9GW7b+09E8RW41C8a5lf5fN8zO5Qcd/61t6zoWi3HiJ7y5t3KToHdVIw5YcsR6k1HrGjS6lc2Wqfak8qNRui24Kk9SCOufetPxFFGmm2l8r/Kq+XJ7dwf515GPr1YRdTDuzNaeGjGlGnV1scckSeHdfs9N0LWJWubli0Fo9vkKvfcw6L7n0pPiXqusaZJbtJrcaR3fO2zGQu3AIOQDjmtbS9NsrDXLjXzfpfm9gSJDH/y7r1ZfqeK4Hx9pOoar4guLnTpIbmxtYxuLTKjAnLH5Sc969DC4itKEYzd3bU4a+EhCm6i+RvReI00rwxatousRS305Y3CvHllJ6NWfpMd75kl5LrVob2dsu7BsqPYgVmX+hf2FBpMiCWVbmESSykfICf4R9K6uwsEjsY7lkAV/ut6104ipVUXZbHXhMFhKtBVJuzI9W+xahc7DrazOFG8lHPP5Vzes+EtKgt0urfVGa5LgfLCwUDucmtWfVrVb0WdpNbxTS5PmSnAGBnk/hXGx+J7zVWfTry2WZp5QsMobYI+cfiK3jRoeyU18TR8zJ4h4hpaQT+Z0Nv4Z8PancRWD6vPJq0p+VghVCMcZJrT8Y6HpPhp9Ojn0aKOWe1Ks6uSrMOpx69K6rwr8MZfD2p2epHUUuS0RWYMu5AfQH0rifjBr08ms2umSW/kW9qTJExbdnPGAf7taOjy0tVqdlObc7G/4MtdO1mxaRU8m3tYQHEY+Zm9ATVrUvAusXWkfabO8cSFw32KT/nmTjP1FYnwt8T6bY2zWL2FxdahLLkeUm4Kv97Fdd4u8TX3gx4b+2iS4Ny2GE0n7xeOhA4ArOjh6Sp80h1KklOyJoPhvHaTI1+beSL5Rh1yAcd/YmunZPCOmWrwXR0y0O3DDKgj6VkaPrJ+Ieh3FussUck8SpLGCQ0fv9a5/U/gveQzPJbXkUyHkeYCG/OtZXjG1GN0zFXbvJlaVIXdvLKyxZIVv7w9a9K8CaUulaAJxGI5rs72OOcdq8z0iwaxWSx1B1D2km2Qg5AXrn8q6u5+LOifYDDptvdyOFKJ8mwDjGea+fyTDuOIqSqfZ0PYx9bmowUep6KZgx+bB/CgMuchRivEz8QPEb2MdvFLBBsGDJs3Ofc54rGm8V62t4kqeI7iO53DOWBUj029K+sckjx1GTOu+K/hkrcrr9tENkmI7gAdD2b+n5Vi/C6CyfxpHNeTxwi3jZkDnG5jwP5mtJPHmqT6bLZatZwanazoUZojsfHr6Zrknv8AT7DwpfwTWU/22aZWhkKfdQHkZ7HFZSmkuZHkTwT+tRmloei/ES11vS9Qk1jT7+4isTCMGL5/n9Meh9a8q0HxRdaZqz3p3TO5JlVpMBvrVLU/iRrB01dPiv5jBGMKD1rjGur0rJIFaTdyzLzj615lSUqj5o6HuJdz1LxT4v1TVtYs/EDxKLa0UQOIslcHtn1qfxjqgTwkstvICLorsIPUda8stvFeq2ugz6LFcbbS4kErxlQSW+vboKR7/V54rWwIkmETfuYduTk+lcNfAKvVhVbu1v5npYbGyo0Z0ns9jpNF8QKQIrkFU6PuGQAe9a+j/D+88UeIJE0pkksA2Wu9uEA9B6muk8E/B+71nytR8QQ/ZYsA+Qp5f/e/wr2SP7DoFgljpsCIEGAqDAWuyNCNJtvfsclKE67tDYydH8N6P4H0sRWsCzXcgwzNyzn1J9KXQ/D1nLqE11HaQxF23yukYXcfSrMNpPqV5ySWP3m9BXU21rHbQLDGMKv605NnrWhhYckN2U5ELOB2HAArL1cD7Si91QVvyRgNwKwdUXN859MCnlFJxxMpPsePmU70UvMqJjHIDA8EHuK8Z+Lmi3Gj6fa28V0H0tpZHt4SPmhyBlc9x6V7PnFeQ/HLUN6WFkI2BjRpCxHBzgcGvppwjLWXQ8WnWnTTjF6MwfCCvF4EsJGt4o40vZ9txu+Z2KqNpH0Fbe4vJGv3ssOlM8A6Sdf+Dx02O286eS9kaKUybFgYAYYnr36d6kj8P6jYWj/adVtkW2bY1xGPvn1yfTpXBLmp3sr32PUXs5wvJ2a3Lc01tZBZNQmEcZ6RDl3/AArjdduNOvL1pbSH7Gvdc8H8O1dDpHgu68S3sg0+SS7xy08h2p+Z5P4VqXXwP1K4TA1aFJf+efltt/76/wDrV4WKxNVVEq2h6eEhR5Oak7nmZhnFstyiP5DkqsmDtYjqAazrhgxJZee5Xg//AF69g8PaNc6LfW/hvxHYPLp8kp8qKUjy92OqsO2fxql42+G2mbJ7vSb+2tGjBc2xfO7HYZOc1VOcZq6Z0c6i9Tye3uTDMCJmUZ+8nUfUV1rC51PR3/s66hmkVPny4BB9hXDahZ3EV2YYGjuuM5hOR+PpWloulahHBdySOYtkfmKAe4713UKk4aRZxYyFOqryV7HZWQljtoopmEk6r8+CMg+9T+cN20kA5x94f41mtE0sNnNJw2CTjjOQOvrSuik8qD+FfUYRTqUk7nxWN9nSrNJG/wD29DpyG1stPnuivJcFVDH1znNWdG8QNqVzNbXFuttMo3IobduXv+IrmNgHTg9cih5JI7iK5jIWeE7lb19QfY181j+FqVSlOpFt1HrdnsYXiCcakYNWhtZGl4k8641byTcOlukYyiuQCeeoHWq1vHDDEVjXb9B1ovp3ubs3Dps8xQQPbFQAn1r2cowEaGEglo7annZljZVMRO+19B+pSbtOkjwcPhSTgCse/vI/KhS0spL3anzyQnds56Grt7EJolRhuBcAj1re8M+OtJ+GkU2mzaRc3E10RKzwsuMdACD+NcmZ0VKsoyelj18pxLjhnyrqcNY3hhjZryO5U5yAI8YFSr4j0tJW8z7RgY2kKDkd888V67b/ABXuNejePQvBt7cyspCyOilFPqcDH61y3xHfXbXwRbofCq6JpltKrzEiOQzuT1Y9Rzn868qWBpPU9OOMnfVHIR+KNLknAX7SIu7eWCR+tGoeJNMSICBp5MnnMe3+tem/AvTNLg8NTvJeW10984nMLwr+6OMbQSef5V6Nd/8ACPWl0lreaDA/mKWx9nViR64ArN5dStzGjxz2sfKmpaxbXlg8NukvmtjG4cVH4bvlsGnjnDozYIwua9U1Sz0yLxe8Z0hE0u5YoN9tgoSOo+lY8GgaPbwanJLZiSRg32dizBol7HiodGPK6aKWJT1Zzra3aN953H1Q0z+2rEnib9DT73Q7waelzCDsfhASSZPesu20Oea+iS6KW6FvmLHPFcjwkFvc1WKgzS/tiyOP9IFH9rWR/wCXhatyaDoZkOUZI48hpAxIY+1Q2ug6PJEsjq/lvnawY1z+zpLuaLEUyH+0rQ/8vCfnTjq1kg/4+EP41INA0EPIbiWXaM4SNuT6VyupaRL9rRNPt55VYE7cbjx9K2p4anU6sHXh0L82vGS42Qnbz95jgYrYsLwCIPLdKfqeK45tKvGlhjMeGkIUD612OifDPU9ULp5saCM4fBJxW88PTcbRZtQp1KknZFmXXtLiGJHic+gXNYt/rGmTN5kGnqZQPlf7o/Ku6h+Emn2ag3ktxM/oG2itS08GaPakeXpsZK95PmP616GEymdRc6enmcGNx9LCz9nLV+R5It7NOqiG0y/QlcnJ+lQajp95bOGvbWS3lI3LvQrkfjX0PYaTbm2MQs4oowc5RQuTXC/FvTJxY2Ny8pljjYxZYcjIyMnv0qa9BYepyJ37m9DmxWFddqy6Hnyun2FXlPIoqtsZpRhgBGCQDzRSOK57r8StOayttHmExe2d2VI3+/Ge6k9xV/w2gkaIHlWKg1P8YIIfI0yVSQ5lbIzx09KreGopJYFWM/OQNuPWoinyalv4j0LSLBLHxDqMC2Yjil2yJJjO44wazNX2/wBtXSrg7doP1xW9o1zrkmjSC/ghivEO1SOQ3oTUNto8i5N9FDO7sWeRCVJJ9qmnokVLVnMPFmmyRgjpXYS+HLOWPMTSRn0PNUpPC02D5c6t9RW1zOxy0kA46VA0G5h8tdJceHL6MgBVf6Gs+XT7mFv3kDrjvjNO9wMdrBXGcULpiMORmtLZtODx9akVKLCuzGm0eIr93n6V5vPplm3xQls7nR0vo5An7xyQEOOhr2QRgivNNZ8Xf8It8Qrm3lsftFtP5ckjAc8A4xVQVpETbaOQ8b2lna6lILfTf7MCDaYkYkN7jNdT4K+GbeKfCaakL9rTLlAkkIPHqDV+/ksPiL4n0lIFliEW5pyE6Y5UV3Phfw3rWnaddWt5qZTczSRw7QQFzxXVCNpXOectLHN6d8E4bS5Et7e3E6oQy+UqrzXQ+FYINM1m90+6ggi1BXMiXLqC0kZ6c+3SsPUPFuryJf2UN2IriNSqIE27/wA68+tde1iy1C3nuJXneI87jk4PVa5MXino4vVGmGSTcXome567caxDaTz2SR3kSofkhOHzXnulXlr4iiuNJ1K3ZXLebFHJ1DDqKz38TapoOpJe2V00ljcrvjVjke6n3FYepeK7m+1aPU/IaO4jYEbBivOxOJeJgpQ0aNqdN0JuM9jsLPSrWCS31C2je0ME+1vMOcc9hWpqHiabQZ5r1dW+0GeUL5ZGQF9QO1c/r0hv7K21yzfy4pwFuEP8D/T3qHw54bPiKWS9vJfJ0a1yZpj/ABkfwr/jU0cdKa2t/mTPD2lY9Nu/Gum3PhR7u2nPmyDYuRg59RXM6fqzyapBaaMgEixlXuJB90HlifeuP1fVZfEetwQaLarFEoEFuiDoo74/rXXpFH4S0pbKCYTajN81xMeSvtWlbFTn8JrRorrt+YniHxAkWjnQ9LkCKWKzSDglj1/Ouz8KQ22leHLWxG2Qx9GX+MnrXid5dvLfPKXJIYsT6muq8KeKI7Vo4r3e8cfCYPSsMurRhVlOo9+ppjelOPQ7jxNeRabomoLb26T28qFCNozCzcZz6VlfD3Tbiz0ya4eUrHc/uo48dh1asLxP4kl1QSWkP7nT9wJXGCx7frXdaSy2mjJcS8BIhgHsAKeYVYRqe0i76WXqysLB+zsznfiZ4p1Dw1obz6OsT3MDxrh13YDHGQO9eOr408UXmtS67cW0hnaNIpCtswQqpJAIH1rsdY8Yvc+IplwBHG2PXJr0/wAH39pJoaY+YyjcwbFenQwUaGFipa33R5X1518TKMenU8Qute1G70Gx8Sbo7W8muJF2wKVACng4967T4kCDxh8MNC12Qjzo5VR8e4wR+YpniyHTrLxl/Z1xCF06+wHVQBt3Hhh6EGqU+nzroGoaGk6tbW0qzxnPQg4II9+tefiKSwdSLb0kenhcSsVTat70HZnLTxmOOMBm2jOFPbpWh4cQS6xH/sKW/Sql+CBDnuDV7wqP+JwxJ4EZ/pX09VuGU1GuzPl5pTzWPqjq55VhUM7Kq56k4rz668QXOiazd36mGe3iumiUZwB5oBLHHUDFdL458OXutw2dvbywRNES7CRjk5HHAqmPgx4jt9LaZbqxlO3cYwWB/lXxGVZf7GHPN7rVH2eKnObSS9GW/DniODWluRHMsxglK7gu3cOxxW9jIrm/DPha50O3nnnWNpJXwzR8hR2BrpEHFfNZlThDESUFZHp0OdQSnuZfiCMDRnPQIyN+TCsnWLOG/wBAG7LLulKk9uBW14jQyeHLxFO1igwfQ5FUbzc3htHbbuxIMjjPAr6fhr3qU0+/6HlZl8cTP+GunxP4hIRBBtgb98B/q+nNe2Weqxr8kuPNhAVhHyAOxHsa81+D8aLqN6xIJEIXB75Nej6hpzIom06KKO43ZYMMeb6rX0sItR547nDiGnVcJbGfqmq2VzI1gJNkksnlxqeCM/eP4c1taTF9ltPsqklLdiqtnqPQ1wes6a1/q8F3Y2iyxxqfmZzlXz8w+orotIiuE1O8ilSRFCrIixynnjk81pTqczuctSnyqw74hSTzeHktrOLzpJH3lR2ReWJ+leaf2xfrAUS72IRjaqgV6jHYRXq3dxJNcyRFTBGi8lh/Fz9eK8l1fTrrSJnWa1nhhLERtKuMjtz614mauu0qlJux6OAjTu4T3On0HXp9RlGnNEBBaxefJJjgnsPzrcYtIsTMwP8AEMDHJFc9pc9joGkx2N9MsF9qUZlYH+Ff4QfSuhRVeKMxSrIpxgqc1wUK1Ve8m+x7EqFKUbNGXq0zWlhcyBiphQybgcYxzmsDwt4+msVuZjIbgSDue/rXQa9eaTDMNO1CV5I7gYmEXJVfrXl+pfZdPu5Y7At9lDkKGXDY7ZrtVSrbn5tTw8WqfNyRR6ZrHieLX/Dmnq7j7YLtWZVUgYAJr0PSVH2CLgcgE14R4clN7e2yI+VVixHocV03jnW7rR/EUIiuJ4VNvHkISFPWvRp4uUKftKiuzhlTvGyPYCqnjA/Kk8pOu0V5z4O8aahqQ+yeUZRAu5pWByfY12C+IIZBHHjEr/eA/hFejSrxqxUkczjbctQXdrcXc9vE+XgxuwfWp1MbsVWXJHYNXmkdtqD+L7ufRbtZLf8A5bsDgD6eprW0vWrHSL26hTdPczTKka9XdiOfwFKNd3tLQmx3IjI/iauF8Z+C7qaZ9a8Ot5OojJmgXhZ/Uj0b+f1rukEpXLqB9KUg+laVKcai5ZGtKrKlLmieOW3jC8vPDN/o9zCtx5kRiMcxIaI9yO/B7HoRXNafdfZLZraUkhW/Su6+Jvh17e6TxBZLsEmIrraOjfwufr0P0FeeszHmQhj/AHgOteFXhKMuWT2PocPOE488Vudnba1Mum267w8YGxjjrjp+ldRp8Flquiy2F1k210oztPzKfUe4PNed6GzTxy246riRR6+tdnp0MiWKGPrXBJcrujv0nGzLlj4Sj0DQjaGaO4d5HmeRRgMWPHH0AH4V4n4h06S51i7kCtFC1w0fmspCrg4GT6cV7DPqdzNPBYFhHJI4XexwFGeuas6p4f0HxTDf2jyNZWlvII/NWUYlYDJ49K7cLTVZuUtDyMwn7OEYI84sfC00fhqU3mtQ3YjhaVYoJd5UDpWjNZeIdQ8PWME0VrYaVIoKXRb5jgZG41nQ32j/AA88fSHSgNWspYjE0ZBLRHvjjkVSvtfurtbnRWuPK0t5t8Ic/wCqB5x9K758kY6nmxqStyrYzz4Cn1e4MljO88ScPdOhSL8CetZ2o+DrvQYPtF9c2gXqqLOCx+gFehX3jG503weLC3hf7GY/L+0LDtVvcZ615THb3V5KLsxPJCHwGfpXPUUYpKIQ5pas9P8AAHifXLzQZ9FtTNvVspcMwxGn0PU1wfxEjuNQ8SxxmOV5oUEbuV2+Y3rjpj6V0OgWd+iPIhS3iVSzMW+YAe1cVea3f3Gr77m4eYk4Rn6quaaqS5dS1FxldHS+CLa68N+ILPVpneO1KkThWxgeleteJPF9lr2gNZWPhqe6Fwm6OchVAYdDzXi0+urPELfapZV3AMe46ium8Lawf+EUuoDI6zMz7OeFyOAKwjXqwXkVOlzGVrvj3xRptzHC+nx6TJFjPlxbS4x03eldXpHjW+8RaCIbnUZHt2wsu1yssB98dV96zdB8UReLLBtI1ey+1Txow8xcbuK5/StPbTfEkkcbiF1OAjHnHp70q85SV1oyaS5XY6eEx6NqE4gaS5MilWI5DZHXJ71Vgt7kqAqBB+ZrsLDSvtEAaRAH6EAYrTh0WNOq1tTnNq9rNnQ4xWjOGTR55Blixz71T/4Rl1upm2krIB1r0yCLSXvRp8moRW98/MccnCsPr2qfUNAnsE3TxrsZdwdTuUj60J8ztcpxa1seSyaXdWQ3W0ksXsDkflSDV9TgUrPClyuMZ6GvUbzwzN9hhn8tZIZV3K8Z3Cuc1RYfDl1Gi20V9emMyrD95Yx2Zv8ACpnV9nHmvoOFL2r5UjnLHwmPFPlmS1XTzI20SXZEak1LqPwf1vR7Kd7eAzYJXbbP5pb3wOcVleItSuNfu/tmq3rPPgDy414THQACprLxZeadepdWuo3cUiYAL5x0x0rKOJq1I3ULr0HLC0IvldSzKeg/CnWfFFyBFaPaRqcSTzKVA9gDyTXuvhH4XaF4Qt1nkJursD5ppuT9B6fhXKaF8XtQtoIEvAL87yZJFwPl+nrXRT/FnQblEkMNzyCdm0cY/GhYuMVy7McMFd3bujrZ9QaRTFboUjHHSs9YJZZQsa5djgV5VffEXUx4iGo6Q0qRrgLHIPlZM9Cv9a67TvjDC885vdKEZAyrw/TpzSjXileV0n1O+NTk9ymj0eB7bR7ZY5XzK3LHHWqmt+LdM0DTvtt5NtTOAg+8fwry3WfiZLqyrDZ2L6fcuMtPK24AegrznWtVkuL9p7u7e9uOmGbIpyrxqNU8Om2cUack3VxUkkew678bdOs7qEadYvfQyLlnztwfSuc/4XFezvPFPpFuJJGDwMxI2r3B9a8sl1S8aPYAsfGPlA4FVVe6Jybhyx7967KeWY1vnT5X6nNPNMBFcrjzHuei/FPQ7rSJ5dZsprSaJwm+E7lck9geeK4z4z3tlqOmaVd2F3HcwypIAR95TkcEdq4yO5usGGWP7TGeqkcj3qHWIrePRgYfMGT8yydVNdFD65SrKjX2fUwrzwNei6tBWkuhtfDbS/HOs+Hr2x8Nyw2+nrL++llfb85Hbv0xWxbfBrxDHcLFd+I7S13tn+Jhn2BwKzfhV4tv/DMTm1jS4iln/exOcDG3qK1vEXiDX/Fl2ZmfZFGdyrBwqf4msKuOUKjpRjeS2NIYP2kIznK0Xudxp/wy8RaQiQDx1eRooziGBAMH0zmttPAslxtSfxhr7nGCDOFBP4DivOfDvjDxDoV1dXUrNfs8XlkTMWC+hxWuvxb1S5tJ4/scNnIqZjl64b0INctXH0aica0PeR0UcFOm06UvdNzXfAXhPSLVJtf1O/kiDDDT3sjYY+nNcder8OtKmlGnaTLr0jYxLI7Mqe+Saw9Rvr7xNIJLyeXULg987Y1HpipLPQWFq8QvFicD/VQ44+tc9PCV66vBNLzOqeJw9JpSfM/IqwQ2Vzrt9PZWkVrbOVIiQHaOPeq6IqXl5ERjfbOR+da2n6S+mSSiSUyeYARnsKzNQxFrcW3gyW8g/UV2UIunV5JbowqtTouURlw+6VQjboVGIzt2noM/rTCK1dZRV+y4x901lyEKOa+2y/8AgI/P8xf+0srXl0lpbmV8hR7Vy954ikul8mItF5jAZ9s10N3IZQIY0MjyHaqgZJNZUvw81a1uUlnlt0aT5ljyWKj3xXDmlWSSSeh6uT4ZVG3y3Zd0+8kkefz7gSBHCqSe2BWxBJA1u27d5nG0jpWdb/DfWL/TzLBdWxOSNjAgn8aui0lsIlhkQgxAI3sRTy7EKcVSelvxHmeElRm6tr3302JUXzLiAesi/wA69D8NeAvDWsRz67rqR3EkT+VHFJJtRQOckZ5Jz3rzuBibu3/66LXe6drlpounzGHT7K51HzA2+4bLDIwNq98VyZvVjSqqTRvktJ1aTiu56JAsF3ostrp0SrGq+Wkca4VR2xXhPjr4zXs0+r+HV0Kwa3VpLXzJdztxld2Oma1fEnxF8TTzTWpufsURQGQQx+W2PQHrXm0c6Xt4ZJ8Nk5ryPrk5LVWPp6GUqo78x1Xgr4sLp9npWgXHhqwmtkZLfzlJSQ5YDcT685r2PxTf6Do/kTJcSi/T5Iyp3bR6H2rz/QbHTrnQoFeGMjB6qM9aytX1h4J59OnMUuxsrPNkvt9CaVWvKMNDlng7SlZ7Hpl/4h0rWvDoTzoUv5FJErjAix357mvPZ1u9TtGEcytJFiKMqNrN68d65q31eRbjy0khSEn7wG4muji07VL22l1a0MkNnANyyynZvIPRfeuZ1ZzeqOflSNmXVptI8Lvpl3bWsTXICqQoDxEdSR71x91pFjLcmSG6MMZT5c8ktWpDp91b65aXdrqGm39xcRmctLL5gB7qwPeuK1zVZzqNxmMBg5yEPyj6D0ok5StzMuKSNKO38rC3NyioDkgNnNVNQmhkTy0uV2f3EXArP0uyvtaZzHBLIi8ny1yTXU6R8Opr51nu5ZrSE9Eb75/DtRTpc8rRV2aRTtzdDnLCwl1G6FrZW8s07dAgzj3J7V6X4X8DS6FG97fT+dcmJlEafdQEc89zXW6DoFnpFmIrS3WJT14+Z/cmtW4iT7JLz0Q/yrecFS03Z7GDwsZx9pNeh4VoOltq3iq2s438sHdlupAAPSvara2ttKskgtkVMDBwOWPqa8q8CKE8cwORkhJD+leoSybmJbk1tlOEVdc8tjzsbmjwlP2VP4mRyMzvuY5NKkfmuEAGTTSdxwAST2rRt7cwJlvvt19vavosTXjhqem/Q8DL8HPH19dt2xPLEUYRRkCuO+Jdm974HuNpCmCVJDnuM4/rXbFc1geNYPN8E6qD2iz+RFfKSk5S5mfo06cY0HTWyR8/JEojYk7XHr3ooBDOQw6cUVrc+RaO71e6a5stOuzczStNklJJS+3869E8M2l/Jpf2m3hd0jXl1/hOM15xqegaxoN9b2mr2wiI5jcEFXHfFd9oV5JBZhYp5I1dcMEYgNx3qY/Cb15xnUcoqyDTfHni+2lnWOe1uY1YgCdcnH1FaJ+KPiSBgLnRrWYesTkV5xba/LFql3HFpl1c4cg+TGWxz7CtBvFEEaEz6dqEWOu63bj9K5LzR7UI4FxXM9T0mD4ssFH2vQ7hCe8bhq0IPixosoG63u4x3JjyP0ryJfFukzAkTmMDj51xinweINMCEJfREZ9afPI0+qYKe0/xPaYviN4anZR/aCxk/wB9SuPzrXt/EGi3YHk6lavn/poK8Jjv7K4TKvDJn1xTXhtz0hjJ9qaqPqZvLKUvgme/ldPuj1gkz6EGmPodi44hAJ7g14KlmqqHiZ0PqjkfyofVtVsz/o2rX0eP+mpNWqplLKZLaSPb38ORZPlyMB6V5R49+FdxrHiCbVv7QjhgiRfMQg79o5JFR23i3xIkAMWtSv8A9dADVabXPEdxfPctqA3yLtYZ+Vh7jpVxrLqc08rrdCO31fwPoOkW8Wk6tcu0kgkabaQwI7Hjp7VJrXj9r6FbjTtYSGaBtqk9XX3zXM3Hhi2kXYbYbevySdPpVOTwvaSwG3Npepg58xCGJrR1YuOjOeWX4hKzgSSeJJtevHku545JY+NyfLmq00gDA7mye3WqZ8GpBKXiurmL2khP9KtpYyWab/tEL8Yy2R/OuCdPmd07nO8LWgtYmvpKrf20ulTnEcx3Quw+5J2/Os42l3azSQSxeXJHwfrUS3l8DiKSFz22uOK7dfDV/wCI7Gx1GYR2M5GycytgSAdGHvWCpzhOyWjNuV1YWa1X5FPwe0ksF3BfIZNOuBsmZuArdse9ZnijUr2y1NfCdhZzRWrkBIVPEuf4s9816R4o07w1F4NFrDcPbXFpGWTyem/HVvWqfhTT4NV8P6Zf3Ey6lexK3kXJGNnsf/r1wYmosJL2r1v08zthQcqfI9P8ihZwW3w60BJpAk+t3a4UA5WJfSsqR/KtpruQv5lyTI285IqpbQXus+Lrj7ZMxWPLOjDhcdAKZruqHSrqNZoorpZlICPwBzV1ZzqJU47tXZnRSvzS0S0RVBtrmwkCsqzg7gSfvfSo4kljTKt8wNQxaratK0R0uCN0645A/WtbTLqG8vREbRVRFMsjMpxtFdMHyxUZQZ59XD1Z1XJTRr6NpM2p6tZ2cxwsQFxce391a7bxXfJa6QlqsoR5mCIvcjPNVfAto0mnyajcRhDcSF9w/iXtXNeJJX1jxRHcLaiSO2fbG+8gqO5x3ry5SdbExjFe7E9P2fJSaW551qSPb69dox5EhNeneD7mRdJt2GcbPWvPPFUfl+JpmPR1Vh+Vdx4Pf/iSQ45GMfrX3cp89GLPisPHkxU0Ynj+5abxPBknIVBnv1rWS5WTXpRMuIryF4hkY+YDIrn/ABrMG8Woo/hVOh59a7SwkvdU8OSalbS3r2yErvkijkKkdfevIzan7T2S10T2Vz18pupVZeZw+qJhYPYGpvCrMniKJgflAJYeoqHUZN8cXPrSeH5NuspzjcpFfWU0pYBp9jwJaZkvVFr+1ZLjWvMkkJMk/Of96vW7HUn2chsHj/PNeGwEf2muSeJh3/2q9igbaigSHj1xXy0Op99itOU5yw1Fn1eW3bJjlWRCD+OP5UQvlBWfYgJr24ODguSPwNT2su5RXyecxTcWerJ+98kLrIzo1zn+5/Ws/UAB4Ziz0LuP0FX9WOdIuB/sVzusXMi2Gn269Hmfj1+7XocOPlpzPEzH+JAs+DQ0V3cOpKlQMODgoc8H869HsYrhbNpX1S6kupm8mOJjkK/dh7DrXA6NpVzdRXSWVvJMwAZthwQAevvXbeHZ55pbX7Zut5o0KoG4z717ka/JUUXsznxEOeTt0NX7ONItduQYYRteUjbu45b61mazcaob61W08mQCIAzISOG7H8Oa2dXgvrjT54oTDIApwki8H8a5zRLqbwwllpGpPHc3coeTYTwmfuoD64rTG1Pq9ukWc+Hp+2T6tHS3N1Pp+khE8qHy4wIz5mA59PzrEv7m+vdP+x6/awpY2gF3PKHyHA5C+3NR6rqmgapbvLqMbxRaa2AhbaTKegA7kVyXiHW4tJsbLw5KJrqd8XF2ztkkdQp/wrLFYqM6ahSfxfkKlRlTk6lToeVeIfGlxqviW7vJYw6SOfLGcYUdB+VXLPW7m6tra30+eazuHYiQhztx6+1WvF9tpOrNNdWtuLW4HO1MBcfSud8Na1qugTXUmnGDMkRjfzlDDHsD3op06VklsZzxFWS3LM+q6rFeSWyXDTyoTuKHdnHfNXrfxM8tt5dyPMduDkciqmg6tfRa7PeyaQdQmmQrgRkAE8ZwBV9tE1y/mQWvh+W2Zj8zhNoP50qkKSW5EIVJdGdp4HS1fWY2t5/Ni2/MSuMHFafj+9DeLIoCEkhNunA5IPNZvhjStS0ucteoI8jAxIG5+gro/E/h2C/1wXLXLRYgUMscW5seuaxrVI/Vubpc3p4epKXIlqcs+s6hpQaRZzGjDBK8ZHvUemeJy9wY4pWJddvLV0MXhXSJbJ1muLiYYyVlmVOPoOazP7P8Maa6TwQQMY2wPmeU7q4qeKUdHe52f2c3G82l8zpJLe40jTYFtLp4J5fmkHXiqnh+21RdcbWb+3JY5EE23gj1x2qtqnia/luLNbGFzNMcBnjCLgeuc4rbk/tO6VVkt4XGM/PcMw/IYr2Y4qTtNU3ZHPSytVW4+0+46c6/qEFruK2aHt5kmM1nnxNrF2XiS706HPAZMsRXO3FnqzaNNOgs4QGCQiOIku3pk1h6rZXWja1AlzLJdLtDyKrYU5HI4rgrYyrUblLRep6yweEw3utXZ0Inlgubo311NqVvdRm3khLhVbPQjnqDyDXBSRSWl28EwIIOMHuOxret4tIv4ft8f2uzuoZA0an50z2Gab4ze2/0LUsFVuCEcn+FunNcsq84VYQnqpbGcXTkn7NWE8PxOmoJIq/L0J9j2r0vSrVfKC9q5TwlaWzWDeZMBMGPy+ldfp2UlCk5FXP4jpj8J5t8U7mXTHEcCl57sgAA4xGp5/XFcJp3iGbOyfemT0BNej/GTw7DqF3pV428bQ8RCnAPRh/WuGSztLS3RJNvycjmu+lQU4XPFxTvPU2tG1hLG+GoB4nZBjy5It+4GqfiGW08Q6hFcQad9jEYIYls+YT3x2quk28bYIGx6kYFSpY3M33pCAf4V4/WupOFOPLe5zRpSbvYqajJPcQRQXd67WsAACs3AHoBT59Thk0QQWMJWKM4346n2pmraPJ+4t1QtLM2AB0Ud62dP8Lj7GiAEoDkj1IrGU3LZGygkeb3mr3lpfySSSSbXVlK5xkEYrHtTJPLG7Bz9T1xXY/ELw2+nWVpcYwz5Ur36k1xl5dN5EMcAIAULkDmritA6lk3BkvBKi5boB+leweG/Dcq6AryxbjcKrYH8JrynRrM3erWkKFQ6oGYHjJr6E8GzNe+HUZ+dpKiplG+hSdtTyzTYLvw94wuGgQYG7eMZ4NdnBptv4jtpHSDytV06VZcEcsDg4PsRXaf2RZmK7IgQSXCFXbHJ4qDSNCkj11NYjkCpLZrBLH6svQ/lWfsveuTdI14LZVhQhccDipGVUjLspZVGSAOTVgJk9M1OkLDB21020JueJ+KLmzv/FU9xYvJNGAuN67Sp7itaw8aaxZ6TNpNtEHtpEPExyY88Hb7VJ8QdNTSfECahHGALggsBxz9Kw5buARwzdMPhq5vYRlSlJfEjoliJRmk/h0LkGta7pWjXFnb6tIkQA+U8gjPbPSud1bWLhLt1gObq6T95OecDvj3rqLm3W88PuU52qR+I5rlr1I4xbXzKTGg8uUKORnoa4YRpqrSdT4X0NK05+wn7J2kdH4XOn3OkfZ57dd8f33b+L3zV680vSponSMRjjsa5i3nSK3f7JIVST+93qVQrwb/ALRtc/5xX0U8TCn/AA9ux5dDDxqU17VrmMzULE6dI0scmAThSpxVmwuUvrEO7iN8+WxAyCfU1RvjaMJd8zSMp4Gas6HYkWALQmLz5wY9/HA6mvFzOoq1NScbO505fBUazhCV42OltbVRpKXuwSOZNr/TOKXV7FItRSOJDteLdj6GrgeKLSr6GLJVMOvH50T3kUl/YSspIaI5A+lY1pOWBVzrp+7iWvI5HVJLloflmYF3EeT2X2q7b+H7OTTgpZkk3Z39Sal1GxS4tHspZPs0jkyRyt9z2BPasqTTfEtnaII7WW5j674mDAj8KvLcT7CDirKVznzGlzVFKabjY35/DVrdQxL5ywrEuNwXJb61Clho+lkrLBLM6ng/3q5u41XX4Y445rG4hw2RmNufatkReI3smvZ7ORFIAEZ++R6qvWvTWNrxes1b1OOnHC3bdJsvLqcPmNFY6aqjb82R81c74stmg0rc8YjLnOM1dtpNR1W5zZ2dwWRcE7NufxNUPE6agulY1CN43LfIGI6fhXTh8Q51lC5OLdGdPmpwa/IXwFDusJCFRmafAB64x2rutNtwnh1wGMB3nJXr1rjfh2Sumzs7oqLLlQerNiukuVuLnRYrSM7WE5MhB6c14iSeYT5noz0rtYKLirl7XIorW3hxu3CMu7k8t6VwXiCV4ba0UIVFw25gDyRXc3DGeS4gVBNBFBtYns3bFc1d6b/a1nAI5Yle25VXP3x6Z9a85zisZzPa50uMvqvKt7DR4nW10wpa2jmXG3OOMetQaPr90lnLDb2oSZ+sp6kmmXej6naQJusrhcgkSRruA+uKjsNH1dIReNbPJbKcs2MbR619F/aTjrK1j554WT0Tsze8P+e9vP8AaJGkdXxluce1VL7bcarYsvVcof8AvoVt+HLOWO1laaORPMlLLvUgkev0rHddurRjptkP8651VVWt7RdT1KcHDCuLd2kX/sEuqrEUdFCBslvrVa88PTRqcXMbcehrS8MTGSwct1BI/wDHjU+oyhVOPSvOxXEGNwtd4ei0oryM6GT4XEwVaort+ZzOhWUlvrnnzbT5aEqOuDVnWNRkOtScgBVUD8qm0ra+oTHn7tZGqvnXrkHPBA/QV3rGVMTTVSq7tnoYHDU8PVcKa0O28MXsj6R0U/vG69awtYvFg8Vzq+AkkY3Dt92tXw3tGip7sx6+9cz4lYDXLlhyV2j9K7qCcuWK6nLiJcs6j7XILL95fQnjCyA/rW7caeq3sl+koWZUCr69awNJbMhz1LoB+dbN/Pe2sjz20DMZMKjOPkGOuPeu7NZL2nojw8o9yF3s2c94k1GW9vL+Z85CbefYYrlLTmReuK6bXY7sTXhvQBNJEHOBgHIrmbYfMPSvC6I+9wDTi2j1Tw7lNCtjuIBU9/c1jNZWmqePRbXsxitn++w5PC5ra0NT/YFpjj5KzdFUzfEO4nG/ZbKcsi7tuRjmtqkeaCR5ikueo/Uu30Ol2cqw6HbDKnbuYYZ/Umn3KXd5pcMN00kMUWSVWQlceuKXV9Jca3LvnMhdQ0bRDrn2rTsfB2rajbKtzJ5EBADZPzEV5lWhXdoU3c4qNN1NbHKizstRmXys28KfKHjXLH6Cph8M59RvTKZ2trNu8g/eN+HavT9M8N2OlxKttbqWAxvYZNaIsS7jd8x7CvbwWWTXvVpWRhWr0KXux9+Xlt/wTmtD8P2mg2YgsYucYMj8sa3rTTAp8ybknoDWpFZJFyRubt7VIIWJ5FdVXEQpR9lh1bzO7CYKdVqtin6R6IqsuBwKq3qhbGdmOB5bY9+K03hCDLDJ7CszVCosrlnkQHymwC3tWNHCupFzlsdGOzWND93T1k/wPI/A8YPjOPPUJJ/KvT3jyeleZeC5ra18Wie6mSGNY3+ZzgZNekr4l8PQkSSapbt6BTu/lW2U1Y0cK5y7s+exmFnisUqcOxo2lmEHmOPmPQelWdntWFN4/wDD8X3JpZj/ALEZ/rWdcfFDTY8+VYzyf7xC1xV68q0+aR9fg8LHC0lTpo6/y/aue8VtLJ4e1KCKLcDbvuP4VzOo/Fu4WBvsmmxI3QGRyf5VzF58R9cvLaeFnt4o5UZWCR9iPU16GBwqnF1ZbHjZzmEqTWHjo3ucFCA8zI3DevrRTbZwsrOeTjvRXnM5bHt/xQtbiO40h5rNbc5ZRtlLg9PXpTtAAktFXg84rzmz1zUNanX7Xfy3vkt8pck4z14rt/DspXUFtycAnNXdNXBKzOr0248LGWRLEajp90nyytbP8pYdTjkGoB450uxvZbW68VToIzjZd2Ct+oAryHU/Afiz/hJr6707T5mjknZ0dJAMgn61j6/pms2Um7V4pkuXHAY7ifyrA7Y+x5byvc9euPEXgq98QLfXd9o1wixlGLWbJuPr3rjfiL4t8K3dgLLQdJtVuQ6sLy2TaAO46DOa4W20i41BoYbUu8zk/KBk/lV//hG9bhQhbdW7fMhzS2M06T2MiHX7mAkGIMPersXipx96Fl+jGi30q9sNSS4vtJNzCpy0ZJUN7Vp2d74Zkluzf+G7jbJJlFt5STCMYx+fNNtdiopdGVI/GMkZxG8q/wDAqsp4uuSOXY/XBqK8tPCU0im0Oo2oz8yyoG4qne2unrexxWEiSxucbnQoRS90pSktpG3B41nh+USDH+0lXYvHJPLrC35iuXnsbq1k/wCPKB1H8QbrVaS5ZQFNpCtLlRSxNWO0j0G28b2xHz26Z9nrRh8Z6YeZAyfTBrykazaRgpLYh3HcHFNbXrcAeTYAN7tmp9jfobRzKvH7R7EfFGiTx8XKg+jcVFPf6bPFtjuoGz1G4V5AfELsObWP8KfBrDSsAIYwxOADR7Gx0wzioviSZ69pdjazXIMEcJbr5m0Ntrp5ZpPD9ib+4vJL65l+WBJQNqe+BXFaeW06NEjbYxjAI+tbup2N3qc8IhuUAgiVNrNjk85rT2d0oo5a2NlKTm9OyOe1yabUkuryWR5RGqllJ4OT6UeHri6+yT2thcSWsGwvJHG5UMKZrEctja3kcygPGVVip4Iql4d3XF8pOUQxPkdMjFRXoJRaa0OWhiHKonc9B0KYS2Rtp3RLrZtiuGHDDsGP9a8w8SaLrsOtumtRGNyf3bJyhX1U112ma1At2ltuVUY7MHnrSR+LYbKebR9fVb2yRyoLH54/Qg1wQpPDTdWmr33/AOAdtSUK8eWbsebyaZIjZjuDnPcGvQbPSbqXSLCxiunF3qci7weSsI7D69asz+Do57iPUNLukvtIkO55VI3QjqQw/rXWeALBdS125111/dQjyYAeg+n4U6+NtSlNoqOHpR+E6PXb6Hw14T8lXEbLGI4zjODjriuB03xHqN8XVtVS6RIXYoIQvQda0/F2pNqmvfY0+aOEHI96w9OtF0xLtlUMFiLOBxkf3c1y5ZTlGg6j3lqbVIQaUXuYXiy0vH05dXaNTDbKI5pFP5HH41V8P+PbLTtLEUk6AoTgEnJrrLmfTtT+H+oyXcE2m2t1KkCBSJH65LDP0rzN/Cenyaw1rFqchsjB5wna2w+c427c/wBa9qlX5KKVR7Hh4nL1HEOcFqzpfDc114v8brqfkkWqN5gZlyDgYA56129/eSXNrfabpOoulzCPMlt4l2oV7niuMs49G0LSIYntdR1E2yHBL+UpGc/dBqpbfESxsrh003QorOSUbHYsd2D61xSxbrzUoRbS0O6lhoYeg4X1er9S/qKgLCMgkA1TsrgWupQTMcKr8/SpbqZ5NjP15rNlO7Nfd4KPPhVF9T8+xknDGOS6WJry4FhrkqtyolDqfUE5zXq/9rwrAsm9Su3d19q8C8Qz3aLD5RLgZH3clR6ZqCPxTrC6f9ma5bAXbtKc4+tfMV8NUpTcUfbU8dTxNOM+p6dpGqJc3N7cjlURsH3Y4Fali2VFcd4a3y6ZD8xw2HZfeuysYtg6HJr4nNKnNPl7HuU6nP7xY1HH9lXBP9ysa9tlkgs3bIMe9l/Na2tRH/EruAf7hrMts6mj26IyGFWG4jg/d5Fehw//AA6iPPxybqwsbng+4SytdTvGEzG3iDlYmwSvOfrXJWvjyZYZ1jvo5GLMyecu5hk8YNdJ4duzo2uJDON0Ug2OexBrmZfh7DofjjUNQvlP9lWkgmtkPSctyiD2Hf6V2yrc1SVCp01RUqbjLmjueiaLrmqtDAZ/KSe6iV2hncL5YH8Q+vpWxcP4f8tDqNul5eTHIMRLsT6g9gPWvMIdP1fxNqU8ybZHY5eTYdsY7DPQAVajnXTRJYw373ly4MctyOFUAZ2L7V02aioN80vwSIXs3eTVl+bOmF94V1BmudRMNzdadIZBtyWyPunA+8cYrzXV7u01DV59STT2lmmJLPLOcHPsK2fDxR70xs7RAnOUUZLYzWR4u0tbKVNSS3KxyHbLDnAVj0I+tefTws6E3Z3X5eROInGpDmiYh8RWmnO8L6NZSTSEeW53ED25rqhqNrbfZTpVlHJM7ASIlqoyT2BPeuR0hIr7VIYriLcrSBFVhyKbB4h1HTPFotLmN4hHcqQpHIAbiuyrFykowe2rOOhUnCn7S27sekx6ldz3ciWujXOI32SAy7REfQ4pY49em8YJYiO2tIJISVzJvyffNdNYabqaeLtXMNo0un6jGJRJ/CGIz+hpNH+E9wdROoahqcstwxJwvCqPSueWHbqS00PaxNeXNFwejSMe+s7mxvITcXcDl22+TEAMe/FXfFLFNRlilnFtbyWoXzM/xY6VN488MWuhXOkXUEjPPLN5blj1HUV240WDVdM/0iCKeNgAyuPaupYZywqp31uedKpF15a6NHkHh7StL1ER3tjcSR/YvkPy58098+1FvrXh8Xku+OYtDJuKqgHz9D+Fd3L8NZdOhmk8OzKglOWhc8fga8cvtM1TQ/EjDVNPmtnkkJIKna4z2at8E6kcQ54hL2ata2559eFWVKFChrN99jsT4k0mW4b/AIlk8jMMAs4GKu+GdVs9RmuLd0WCWHkBmyWHtXO2sKSK0ywMnm8KMHC/jW5FoVvOBLbIy3doMpMv8Teh9qedZnTcWqD5Ypfie/lOCqYLC3xPxt6ehlanfeILOC6sJUUwRzecuzO5Q3TFcssupReIbOK5uJWR5FYBmJDCu7TUI9U1qAtGyajEuySBjtDY6H3FSN4IvLvVI7m5aHCSGRNrHgeleBhs0V1CuktD0qNSMU1JXPOTcale+IZYLe7kiE0xCqGworrLny9Q8Mvpd7OJZY9pkk3fdOasT+CP7P1B7qW5igTfvjbJJDemPeuf8RACaeG2j2qyg7yMZP8AhXeqlDEzg90trdzjxtW8bUtEjc8PT/Z9RCCTevQHPWvTNNlBZTXh/hWeaGFPOV1KSHBcYyDzXsGiz7wjZrSvG0r2OfDz54DfidYSXXhhJYmwYJkYkehyv9RXl9tpAkbcUJ925r3bWbMX+gTQH/lohH49R+teT6vfR6BaRzG2aYu4RVHqfWumhdxsceIsncjttIPGRWvb6Uq44qxprfabKKd4vKZ1yVznFaUagCulU0cjmU4tNiyGdAWHQ1citURAFUACpRtxTw4xWijYjmOb8S+HodTjWSVC5QEeuB3x9a8R1ixS012a3KJGI5BhR2Br6QkYFSPWvnjxvBIPG14qKMhxn396TViou5d8AWcGqePhAyjytpAPfPY19C29lFZRFIUCKTkgDAzXhXwmsbe58a+fK4DW6F85wAa9+jurJ5lR7lAD1wc8UhO5NpmmzX8pAG2LPLV0UOiW0ahVU8VkTeM9J02AwwK0mzgAYANY8vxJmcuLW2tk2/xTTYpahZHTa5pkdv4fv5Yy6usLMrKcEHHUGvFPEOp6xpawz22sXxjk+Uq8uecV1+p+NdY1WxuLN73TbaGeMxs0RZ3APpXKNo+n3NmIr7W7iRFwAqQ5J9+lRTjU+sQqfYW67k1bOjKMfiezMiDULnxBZXUGoXLytGnmI7tkgDrUd1o7S20e6RIBgbizdfcCtWaw0XR4Zv7Pa/mvJYGVBIgCjPHNc7PrllY3gW7sLgXEcQIQtvDN6+wpZi3Gq54dWT6DwVLnpKGId5I6nT5dumTRpGwjAwWbgdP61S0+Ay2bhbdZike2RDyGHvXGXPi/W5Z/MdA1svPkgYH4+tVtW1C6ltrW5R5YftMZJRCR0PtXlxw852U3oj0ZTjC/KrnW3eiWywPJHpt1b45ISTIH0p0V1pDaYLc6fMWB+Z3+8T9a4Cz1vUknUJeTts5wSeK15/Fl6luFaRZWPGCuCfxrapQn9md/wMYez3dOx1QtbXTdvk2VnbkBZN87bm+bpyavj+zBKkl/qBuWQ5VYvur9K4CTXLFzmeHcxHJ61Cdc0hm2iB8Dris1R1vUi2bqX2aVkei6nqVtPGZLZXYIvzLjgj8Kzb3V7bRktr+9LeWy7URRyPqK5OPVNHZsiWaE/wCyxFXZ5NNvdCnvpZmuvKnWPMpJwCDxQqSlJJXUezFecemvc6D+2dG1KCSWCC5afIO0nAA9alj1XR3vnhS4uYnSL5UK8Fu4rjdCmSPV1VCBbzqVGDxkVb1ESWvieEoN0T4LN6dqmpRipNJdDqpe9o2dkt5dJHbwWGoHYVLSK/AHr1qnJ/aGyB11DG3LozN8wHfaaqTD/R3B/umuZ8O+YNUKNIXABxk5xXDTXPCU7bHR7NSWh3sl/CdOk36hdPIMBUK9c9Tn1rjfE17aXVttsfN8lDsJl6lu9b0oCxknsK5TUlc6XvcLlpCRtHavWyNqddu1rHjZquWhv1Ra8O63a2GgzWktl5sryb0mz9ytx9VgumWaHylk2/vN78HHcVy2lwySaUFhtzPNK5RVHWun07wnpcdusEwkmuAPnPm4XPcDHpXRiKEatWc5aWZeHlKNGKpq+hGfGUdldMljapNER8xdjyfb2oPijTLoQi505raXd+8lgk6j6Vcm8KaalrKVgaOWNSQfMOOBXOQamkJVIre2Gf42QE1jN4TltGNybYjn96VjqrK+ifyhputywlizbJwQFHYE9Oag8jXLjUVSS+gETsPnDALyfSsSXW5VG1rpB/sxr/hWVfatawoXkMkprz1TvL3InW5Qt771PWdOa5SSZb69S8lVsmVX3DHpXMXQYaujAdZf/Zqh8K6gsvhtJkHlrK7AD8auzYkvLZ+oDc/nXu08O6dOEmec6qmqkF2H+EmP9mSMe7H/ANCNT6jJkMTxTdEhaysWjcbT1/Mk02/O5WBr5DMF/tkmejgdMPEytLulj1ZlYj514rO8Q3S2+uSscfOqt+lV9VVow0i5yvI29Qa5C+v9TuZF+1s7YO1NwGfpXu4P36fL2M3U9jU5mj13QdQVdCtzkAYLEn61zt20mqTXt7Dhog+cjuo4rnNJh1ma8gtrkzrY4O5eAMY6ZFehaXbxxKIlRVTGNo6YrSrmKwc4Na2OeWH+sxn0uc/pzeXPHjvKg/Wu40rxFZ2V8unXmoRrGcyNDPAZFU9iuK465s3stdWBfuiVWXPp1qDXIb2bX/OtYwAI1UOTj6162a8uKalT1ukzysqj7GLjU6NncfEHwxPeGDULO5/taQQbbjyVGEQ/dwB7ZrxKSf7LcPCT8yHFeteD/FV54asHtpbOG4DyF2JYg15T4w0+ca1d6rL5Ucd7cu6qp+7k5xXDQpStyyVrHvfXVRX7vU7zTvFVhBoMCiZWdIwNinLE+mK7P4eW9loen3l5repRWOo6g4d7aTAeNOqg57nOa8t8CeHGsfFtjf3N5DFbwAzOSM7lx93nua29Yujqmr3N+7kmdy+G7DsPyraelkb5fSWJcnLRHqc/izwbZ3BY3ySz/wB8IT+uKiuPif4fhh+SVpyOiRrjP514veriY7VJGOoqkcE8hhX0uEwlONOM7as+SzLGVfbToxdop2PYm+LmnbgI9MuGycfeAqWb4qhF/wBG0nb7ySda8bRm3rjceR1rc8qQjnA/HNcWatw5VHY9jhqlCq5yqatWsdtcfFTV2z5VvbRj/dJrMuviL4guEKi6EXB/1aAVzYUGdIBIDLICVTu2PSm3g+xWks0+5ERTkkV4tO7krn11ZUo05WtezI5/Eet3bFptRunJ9ZSP5VBa3FzNfRGSZ3y38Tk1URTLCkgLbHGQfal0+6t/7at7cFmdm4I6Zr7DEVacKL1WqPymjRq1KqfK3Z6lzUOj/WpLXb9lQcnipLgWoNy95IYkRSy4H3m7D8ayNK1pftJg1GZYIcfu2jXJB9CK+Pws4vB+zT1vc+zw79ljHVltaxruMDIFRH8M1n63rUFohislmknbo8i7VA9abF4msjaRm4tZFnC4bYw2sfX2oUGz1/r9FSs2Wb1mFvzxyKznO5WBbqDWbPrs0uqrc5jEKfKIM5BX396dceIYijJDbrGW4z1xXt4SvCnS5JnyGaJ4nE+1p7CQIQcHuuelFWLdS8YLEABcDmivJsdSNDwYJTLO0nLFhXo2ihhrCMeorzjwC7SvcFjkhlr0vSlb+2rcg49arZA2m7oo6146vdL1u5tYdPtnWJ8bmJya4TX/ABJNq2tPcTWoV9gAVWJFafjS+t7fxlqMcgfcJOcD2rl2kF1dPNDHI0YABO2ocYtXHzyvZnSeCdc/snxZa3jWZk2hhs34zketesD4mRMfn0Ij/dkBryC0RLa4tp2IVFOSx7DFbaarZy/6u6hb6MKUYoVz0gfEfS3YCbR51Hc7VauZ8OeJfD0Ws+IJprNsXVyGjHk52rj9OaxxKx5yKytCZG1fUt7KF3+tRKCuawejPSf7a8G3RIuLVAP9q2P+FZfiFfAVxBbfZ0h+1ecqhUjKsQf6VinaOhFZF7H5niHTxxzIv86bhZEc1yt470aOwgs2iQoG3Z5riPKIZST3r174r2hj06yIH97+leUNGQATQht2MadsXMg/2jQpGOCK3k05ZpEBXhz1xWpH4bVRgFT9VrscLbnH7S97HHiQp0Ip9uzy30RCbyGBwo5PNdlbeGEubww4jG3qdtbdv4KjsZIbuJlaWOQfKFxxS5FdK41KVr2IrvxjDdzRIlgybVAJL45Fd1ZR2mrada3oknjllTLBFyARxXldtp39o3E04fawkIKjtzXpngORYIG0qeUqy5eHP8XqK4Ksp0m+Xc+gw9LD10udbk13ocOs3VzZPO8atGj7yvOQarv4Wg0GETJdmYhHQDHqK6EL/wAT18AoRAMn8adq1t59mFbG4ZyfXiuCWIqSlZvQ744GjG1kedSJsKsAARg5Aqhq15pU2pu1xpQnkbGZC+M8Vvato97Ys0jgGDZu3g/d+tcLEk2q65FBCCTLIF3eg7n8q9ShPXmZ4uaUKVOMYU3q33PQNMvjp8dkdE0/7LPduEMQYlZE7lhXrF1c2fhbwv8AP5NoWBJxwu49f1rmPBOljU9ba+ZMW9ogSIEdhwPz5NZvxT8Q51KHToozOLYedIoXdz0AxXz2Y2xFZUkt9zXBpxp2b0Rmz39rpzpPdXIUXHzee5x5hPpVpryz/sK4uopo5IpWEYbPB9qx7W5t7rRUhvYLeaHOHt5DuX6j+6aq3UGlyaEmkW0c8Vqkxm4lG7PpnHSvZoYWvOmoRjb/ACHVr06M+ZzvYtfESVrXRNG0uD5MJ5z49TWX4gdLHSJJEUrcRQQxA+m45/lWjfXdnq2pQXWoWn2gQoqLGJii4H05rZfX4bh5HFjaL5jbiskIfpwOfaqxGAxEYJqF2vMz+t0qtRtStfuecx61daf4rtzMzTQgKCjdORUq6HceK/Fd9eJHHZ2ls+6aZvujHQe5Nd819qV0JZLewt2ES7ifITGPrVdo7/X9IkjlVkhV9xjRFQEjufWuXDUpusuaHK7dzprwmsM2pXVzBv8ACiPB9eazn71dvwwMYzkDIqpjIr73A60EfmeO/ju5n3TELgDiseO1VtQknIOWAUCulMAlIXjJ4FSf2DcRKk0sDxQs4TzGXjJ6VniYQes3Y3wlSauqauyPSb9rCFgE3Ekbc9BXb6PqkF8gUHZL3U/0rjNR0yfS7v7JcKqygA4U5BBq9BBiJXhO2VBng815WNyLC4+m2tJdGjqw+cYjCVEparsdlqzsui3bKPmEZxV3RbaJoIQibdlu24+vIrm7XWhfafNaXJAnKEA/3v8A69b/AIWmeRbhT/yzhx+or5DB4Stl9SdGsrNP70fWwxdPF1Kc6b0Zn6yka31s80rRqCcBTgs3QV1b2Nt4l8OwTanLNE2lkmRE6uuP/rdaw9WSyS4tru6tnuZLY7oI16FyQBmrml6s8HiueG5lV0mbbInbBHINY5nNqqq0F8O53Ri3KSfU5u/8ate6hbaLpsKWOmBiDHGeZPdj3qjaWQs0LtIWzITtKkEZFZ3iXw2PDXjNraMFYhIJIXz1Qnj8un4Vtaza3dnbrcBhIsjhA2/cPy7V6+HqQlH3FuZywc5xu5E2kaRdwXkN49tMIzKuGxweK3Ne8L3viDTZLFbYxPcfJGznADZyCa54azevpX2c3LxmKQFQDwKjl13XdvmxapKFj5BLdD2qpVIJO5s8uqRjdtaHY6Z8I0SWyuNSvf3tqQ222TG4gdya7az8JaRBdm8XS7drk9Z5UDP+ZrwDUPGXjC2eJG1i5PmHhkeqJ+JPiJJ3hm1y7VkOOWrnvB+9SjdnPTpK3K5JI+p1jKgYbHsBxTpZWhiLtKwAr5ZPxE15x8uvTk+8mKz9X+IGvCKOM6xcBmblhITgUQjVlNJpmkqUFHmc0e3eP7tprvSVdtxMxbntjFdpaTyR26eWxAwOK8C8LajNq9zE91fyXmxlwz9vWt34n6/qGl+JbW3stVNnE1qrFSxGTk817MlaKSjc8tODrP3rLue2xy7wXGYXHXHQ0XD+fFsubaO5jP8AeGeK+UdW8Y63BGj/ANvPNlh8qOc10OseNvFmgf2cF1Bwl5AJFV2zjnFcKUVVUJrlT/Q2ryjTpupTlzWPb7nwxoN/GyRvPYsf4Fb5c/Ss2fwrdaTaFbOT7VEvPythj+dePyfFTxXp0qpNcwykru+XDVef4weJbSGGUz2kplGfLTll+vpSxeW4TEx5Oa1zjp5xUXx62Ll9aMtx5ot54dVSUurOcBVz0J713nhjUZdULoyAPBHlyxwPrmvOG+NF3OoF/pVtcAe3NaOi+LtM8UrcQNbGwlC5EazEB65/7Cw7lGTlex0wzlSg4NavY2vF2qaVLOlsbhpbmL5hDAQee249qr6fGl+0d5qSWyeUuETjA+vqawNW0O0NkzxQukvmqS285NZ0WklF/iI+ua96hPC4SKjTpao82tSxOI0lV919Da197RzG1vcrI6uQUB+6Pauh8M32YYwe1cfLoeoQWP2z7HKbYru80IduPrWl4du9kqqTXl4+r7eftLWPYy2l7CHsr3PZLJlubAjIOK868WeF7zV9Ov7O3hBJ5iJbGT1H0rt/D06soXd1FO1ZDbF3XjzMKfbJ6157qVIRvT3OyVGNSXLI4G20PW/Dvhuz+02xnjSIZkVt20+hpYdQupowyxRqPdq9g0iJDYLDIAy4wQfSud17wVaoJLixghMZ+Z4jx+Vexh7VNJysePik6TfJG5wEl/cx/emt0HuagGqOucXgfJ6RxFsV1NtpGmEh3Syj/wB/A/nWvF/ZFsuG1GwjA7B1rvdCnHeZ50a9ae0DjYGkulBD3n/fnFeRfEq2Nl4wdk35khVjv4Oa+g9Y1bTYrJotP1W3N0w4bcAqD1NeF/EtbOfVbWWK9+3zvEfNl245B6D2rGpCmo6O510lWbvKNkZngPT57w3ksVvNM6hQUiB3HJrsv7N1OJjt8O6oqnuEJ/kaqfC/XofDOkarfTW0k/zIFReMnkda9G8GeP8AT/FIu4dUuotNkVtsUAk2krjru7muadalShrqzpjha1T39onmF5qkFrG7i1nZ0O0xkYII+tYn/CwYYgdulSYBwSzDrXTeIdHGmaxPAlzHdRFiySo+7cpPc+tcXq2nW9tBNOgO884zxmojVcldClRSLj/EgBcQWQDe5JpIfiPetndbxRj/AHSTXFyK+7duIPqKWK3kl/jb861XNLRMym4U9Wd4fF+qaq4eKEOwG3IXbVeWTxPLP53kQMe2/HFcoljKgyJHX6MRTzBcAf8AHzL/AN9ms5UK99JCWLodYnUi48S+dEJhbLFI4RgqgnBNRa34gvtGsdOa0EH71XyWjDYw2AB6VleHUmHijTd8zuvnrwWJHWpfGmDp2mgDnfcD/wAiGpjTlF2nqaKrGorw0MibxZqkkrs0sWHGGVY1AI/KptO1GTUppIniiURwO+VHOQKxks2b73Arb8OWey7uyBn/AESX+VXKnG17Exru/KmZ512Y7f3MPy/7PWr/ANqQ6NBezWkb75mQqvy9hWaiSRqF8iI47kZNdFbam1j4XimFlbTMtyyhXXIHyjnFZuMeiNoznfco/a7OFEuX01gsgwg3Eg10ekS283gu8lGkSTL9sjH2cE5c4OCKz28fzvbRRNo1rmE/IQOF+grrNM8dXr+GZdba1gE9lcxqsajAbg9fzrLkfVfiaOpJ/aMB7G50/ez6cdPb5ZUgcnKD8av+Ikfy7O4icDcMtVjxF4zvfFkaX01tBCsoEUiA8kDuDVBpIr7wuI5yV+zPsZs9MVhWjaUZfI68NPU28iSz3ddyf0rnvDkJGpltwYBT07VtafIkmkRsrZXZgGsnQV8vVDwfnU4PtXl0ValVXY71NR07m7qMixWUjEgYXrXM34dtKgQEOzvgbe/NbuvbWsCjkhXIBNZk1rDby6ZFCxaNpkIJ75YV6mQWjd9TxM3bdNR6XRs6b4V1zSNKW8ubYW6W+933OMgEY6D61Y0tLm41VFH7tEG8lhwR7V12u+KtMS8uNGmhkdgwWRmAEY6Hk1i3Gs20ttJLbNEpiHAzn8BXXiZVNY01fmNMJVjTp8smSTzokMsVwV8142yA3JByOKu6T8O/DNrbpL/Z32hyAczyM/6dK4O5lle4M7srMCSArZya1vD+u67ea1YQz30rQ+aqsgwoI9OOtTRoQoq27YYqSlZo9DmsrWz0q4W3tYIF2YxHGF/pXFSwQyK6tFGyhs4KA9q7zU/+QZP/ALtcQ3Hmf739K67HDcosEhgWONFRQ+cKMCori9SK90+0VSXl3Ox9BVPWp5rSMzxudrMRg9AavaYPtHhe1u5MGZ3xvxzjca7Ksf3MTjp1LVKi8ixbSmOdbdcgFVAGevNaN3pU25kMibh1ABOPyFYsb48RW8fPJQf+PV3LTZlAjnjQCRi+489a+YqYKFXETdTyPTwuIcaEUjhL7Qbog7drfg3+FYV34SmvLiALIiukgduGPTt0r1uZkeUOkwCqDxu+9/hXMXiXDa35UWoCPA8whWBPT09K64YWFP4bmzq8+7RRtfD88YzvX8Fb/Ctqz0p42Xc6rkgDKsOfyqfR5by0VIry9iuAxZmc8EDsK1pJkkuowtzlTjEe3qc9c1zzy6jNapjWJlHRM4rxJp/nalY4cqxk2MQew5zV+GygmHzrv5xmovEpAdGHBEx/rVjTozJpkZDFSc8jr1roy6UpUFd7XRxV7RxDSW+ph3s0FrPJELV22nAJesm9a3vQiS2UcgU5G/JxWvc6PdPJIbhUkYglXRvmY9gRTofDMyaR9qmjP2gIWMfZapxnfVsq/Yo6taiK0fypMAIMIvY4rn1uriO7+zS2lxKw4JU45ruF0iDUrCKX5hMyqX9OK0fE2hPGn2yKJTGmAFXjp3qedqLa1dzqpYqdBcsOp59Y+Htbnvbq5nt5owFxHDncfyrLuG1X7WmnyWM0E8jAYKEMfpmu310NNepc2rtBNKgZHEhUqcd6ih8Wa7HF5E8seqFBhhLGG2j69a6IZhVhFxUrHLP2NR89SCb7nOaxcXOm/wCiHTIVkVP9aMk/X61leHL/AFe2mnW1KNETuImTdk+1dTdaFF4g0i917S7yATWfzXFi7NvVf7wJ6isO21e6t4vs0unoxlPB9RUVK9Wa953HCpGj/Djb0KMlxeXWqGd/NN5nCFRgqfbHSo72fUbljDeyXEzL1VyTXcWcpj02Jmt4Iip+91z7Zqpqd1ElutzYw7bndhl6jFcaxDvY7Vj/AO6cXLYX0NqkhikWJ/u8/wBKseGkd/EtmCp4cnke1TX+uSxykyoiODwB0p/hrVzd+J7VCANxPQdeK6E5yjdohYxy0aNLxVCRajp806j9a5DU4kh1yeERSFlfACmvR5tXGlFJngimLzeXiRcjmsS6vdMbULpPJZb4TNlgPlK08OlTp3MpvnqKJxt45SQefFIWx/E+ag3grkW/B9Sa2dRjjn1dk4xs/Ws21PnTfZZM7z+7T0Bz1NdUJ3VyK9JU3oIkUxtxMsC7SccDJqW7stUs1ie5sJYI5fuF48ZFel6f4MsWtIzYyI+oQAbirZGfWtXXkiOneU8xeaGE7mlGcMB0Brl+upyskZctzzC0VmlKsB7YPSio4iY28yMkybjn6UV1pjZ1PgXw7q1i9x9q0+5h3MpG+MjNejaZaTR6pDI0LqBxyprA0C08Xz3Uy6hq19Eq4KmTAzXW20WqWetwW8mpS3CsMnOMVPM7XY0leyPLfHsV6vjTUJEjxCXBLFfan+GLbfol2WIYlz0qz8R7pl8X6jAzAqdh+Y+1L4OiB0G7wQfmJ4o0srDu7tMrS2bXCxWscRlab5FQDrkVb0b4SX8Gow3F1p8j2ynMimQDitbwlZm/8U2FsAMtvAz2O0132neH7q0uY7i5viixE7ogSd/GK2jG6ZnzWaRwcvg5pFLpoepCLdhXW46ivP4lFvfXMPkzMFuCu3d8wwe9fVsT2hs4oSHIAHGK8E07R7aXx14hgdSUjuHZB75rGrZpaHVSi7swn1Wwgui0lvdEocY38VpWmoWWqaxpb2Vn5GyZQxJ5bmsHXLSS11SaKRChLEgHuK0vBcROs2i4z/pC/wA6yjG7HN+7Y9F+LNnnR7Ryo/iHH0FeOy2mY/oK94+KcW7RrRCMct/KvHpIQISccYqkjKRnafNZyxhJLuOGSI4wxxmtq3uojwt7bH6tXnOqIF1SZQOjVV256V2ud0jjULO6Z6db6h9n1lhHJbszDOd/y10ul3lxd6jBG0lqyluVR8k8V4cFIRiGPFdf4Ej8jxdpUuT8249e+DUxa50i3dQZrSXEGk2mppbYe4WQM7noCW6CmW+q6nJeQyQEh41Em/8Au1WjtnuotZuRgpFIGceuWNapWz0+0hjlLpLKoeQr2B6CpzJxhJtrU3wkpqEOVnVf8J4bDT49W1O28xXHknyTyT9DVG8+L2lXVuywaddFuvzECsfV5PDdloljLeDUZ1uCzJEhA5HGadp9poDWpvpdD+zW6dGupyS3/ARXiU4rk55xbPUqY2rzcsWilq3im81+yRCv2e3xxGpzn6nvWv4B037NYX+rXEcjHIt4ECkkk/eI/DiqM3isWEdu+k2VhawyhvnaAMwwcd63tX129srjSpZ7iR1tYRO8a/IJ5W5VDj+EdT7D3rqjztKMY2ueTK86jnOV2j0XUPEFj8OfCkS3AE2o3Q3rbKcEk9z6KOmfyryPU/GGq61NIZZUt45Tlo4xgN9fX8c1iajqV1q+pTXt/ctcXUzbndj+gHYDsKfaugOQBx3xXr4LLqdD95PWb3f+RjWxMp+7HREj6XavIZ5nlkZ8EgyfL+Q4qdpEiITaNnYYH6VC7jLL/CRxTVclBk8rXqKy2OYurFA46D/vnpUqxvEu6KaRMehyPyrPRsPuBwRzt9aupcLtB6H0NXcRai1e+sgX4mTGDs5yPcd6tLqX2y08yC48qKE7mhBOef6VjSyDJYsSD39KqPeCGXzY9okHU/3vrWMoRlJSa1RvGtONN009GbOoybjEexzVaI7pEQIWZztAHcmp1d9atYZ7SAsFyJFUj5TXa+FvD8cttYzs0KyxuXkjYAuSCcV00avsaCufO18POtXaNbw94QstLhSaeNZ7wjJZhkJ7AVe1CysmMcV0zkSthRnjNT3UWqmRjaywIgxgOCSfWmPFqu5Mtatg/NkHp7V4daUqsm5H0dGlGlFRijF1XwJb6hGMXcgZP9WzjLJ7Z7j2Nclr2jyeH76KESs4eMOHxjJ716WRqQViv2cnnbnOKg1TTZtUsoEeG2kkQgssi5XpyAeorfB4h4d6/D2OTG4KOJV1pLuePyF2nR0IDbwc/jXovhYgQ6g+ekQH61xms28Npr9zBFGIkjkC7c5APGa6/wAOHFjf4P8AyzX+dZ57JOMZrqjDJIyhXcH0ZbMcX2xr6abaLSJpFUnhm4A/KuUnivYNS+1RzRvCx3uSQG55zVzxbDd3GmLb2Sl55/uqDjIBGawNR0TxLMsL2NoJI4oEWQ7gdrd+K8OlQVWlaS3Pt1OENWzuPFVjJ4q8E2+p2sbS3+n/ACyKgyzof85rn7e/bUdJhs76zkjuoHG0tEVLD6963PAOuHSdVFlcTJN8qrJt4HPtXrLyWAuBbwwK07JvUBMnFceXJwnKg3rH8gqV1TSl0Z4m+gXlxgxWk0is38KHiuM8XHV7RVsrbTbiOGM7pJXjK7z6DPavpKC6u7GbdfwzR27Hap2g8/hVi7uNNvrYpII7mMnaylc4+vpXrKir6meIzD2sPZ7HyNoj3V1rtuZVlZV+9kEqp+tJq9nI3i4J5EgiMuCxQ7T+NfQnj6DT9A8NrBYGOMXsyp5YUfU4/KvLfEHji6WV9AMCCGIxgvjkjINcc3yV3FfynNClGUFZ31OSubG0j1O8hdPLaM/KPWsi4sp5wyQ2khZTyu0nj1r13X3I+x31k2+xvgFO1ATFIBypOPxpNIS5TUonaVysj7eR7VtCtWUdWcNSjGMm/MrfDvTvsXh2wedCk0ty4wy4O0YxVj4wS2CeMtPju4WdpbQYZWwAATTfCw1vWPEF3LcljaWsuBIwwMg/dX1Neg3K215drf3Wj2dxdwx7I2bDMAOcAsMDmtp1b00m7PyOrDZfUre8lp5nz5qekm7uIk0zTru4jzl2RGfH5Cug+JbPDFoKtGQwsyMMOete12GuSyw4ksZLAD+BiuR/3znip761s9at/J1HToL6IjA8yMNj6HqPwrjs5ThOTvy3/E7amVtU5QXU+btCsbXVLKUu7RTxcnjIIresNE0iG2e4vZiyjGMHB/Kun8U/CxLRmvvDjS4wfNsGbLkesZ7/AO6efQ9q87NzpxEaXM91ujOMGMgj2xV1FOT9yWh4VTAeydpxNyHS9NvL5oxatDCuCJGJOa6zSNM0hNXt7eLT4lbdw2ck8Vx8finS4LUx+ZcsHG1sR9RW94MvNNufEdotjLM7jJYSrg9K8/FxqxpSnd6GmHoxVWOh0NzOktrMABabm+Xd8w4NZFrba3e3bwR3FoFTuVxxVa8knnsJGjdArSyKBuyQQaqaROYbuNZw6Tuyjr1Fehh8VKMUp6tilvodjf8AjufTrRPDcli9xN5XkMfMARgRjI4rmNPuDBcAHgg45qXxRBJ/wnkDQ4JAiOPWodTt5LHWJklTy2LbwvoDzWtTCQormh9rVnThcTKpJqXQ9O8OX+fLOea63UI1u7Qg8hx+VeV+GtS2yKhavUbKdLixGDkiuJaXR6sukkeS+IPimNK1r7I1m0E9jI0ciGc4kx/j1qsnxo+YtNp0IiPBAdmYik+Kvg6e81eTUbW3WUzRjcB97cvGfyx+VcSfDt7LYLK9q/K7QhGGJ+ldKheHqZJRc7yex9FaZqVlceHra709IZrSdQ22Vd+Ce3NYPi/T7LVNKjms7S0t7i0l/fmJApwR0rw3w/rmv6HqKaWtzPFCWP7l+i10uiarfWmuXGoXUnnRyMA+7LKPqK8qOGxdObkp3itkdVSFONP2j3MjxvdajaX8Qt3ZbcoB043Vzkl1JcrAJGLYU9R3r07VdX0DVGvdM8xZLd1V/NA+43qK87u7aNZI5YcmJSVBI5Poa9alU55XaseY8SpUFDqb3h/MXh2WLqsswJz7CqersLN02Rx/Mufujk10vgGDRtS8OapFfSSC9ibdbRpnLHGAAO5zxW9p/wANLa6uYZvEl1IxUf8AHjZcvn0d+g+g/Ou901ZNnm+2lKTiuhleFzFc+F7ZjGvmOWBAXrzVq/8Ah14g8QR+XDaQ2sTfde4Pl/pyf0r1nQdLttHtkh0nQ4rGFem44Y+5JyTW6kkrHEmwH0Dbv6VPIjZydtT51n+AXigWzNGdOmfHCpcEE/TKgfrXJzeENR0CdLLVtOuLa4JxmQYU+4PQ/hX1PdalqllqBjTRHvLRgNksEqAg9wysRj61oSwQX1t5N5axyo4y0Mqhxn8eDRZ/ZdiozivjimfHmqeHpkvXWCRzEB2rDvbI2rKTI7+uTX094n+EOk6pI9xpV5LpFyRxGwLwE/TqPwP4V4F448K6x4RumttYt9rS58qZDujlHqrf06itqMJTldy0IrVacafKoavqYXhO58zxjpqhcDzx1Oa6bVrKLUE06OZSUBuDgHHPmmsTwzo1xY+K9Llm8vmVTgNyMj0rqXTP2E46ef8A+jTWVR6kU0tjn9V0KztdKkliV1dcYO6oPC0WJbtjk/6NJ/KtzXXUaHNuU9gAazvDC4gvGI/5d5P5VhKTSO+EI8jdjB1yWJBGIY9hYZJzU2P+KEjbJz9sb/0EVR1g7jB9DWk648BwAd7tz/46K2ikoo42ryZhSOrQDBO7NdNpoz8LNXznP2uPB/CuWRGbMapuY9K6+ztLmH4Z6lE6Yd7uMgZ7YrR2M0mjn71mTQtNwSM+Yf1rtdDCXOlzqSu2a2SY7ugI4P8AKuUlt4v7N0hbrKxhZC2Ov3q6zwzsW2tFMZVGWWNQ3Vl6jNcWLa5Dai5RldF7QpEm0htv3VZgMVQ0BgNZZRJvJDZH93mtTRWQWlwqQeSFY/LVPQnik1lyibWKktx05ry4xajXstDq9rzOk5PVj/FWojT4ofk3l26UmoOH1DRgFwWeLj0+YVb1pohqMEctsJw44z/Cag1Uf8VdpaKOFmhGP+BCvQyayUVbWzMM1cuWzel0bfiK1M/ibU2xljNj/wAdFU7fT/sts7Skxl84BX061oeJZCNU1aRc5ErHj6CsCxuJ767jQK0gbjDEkc4FehN9DKlDmTknsR3V3b2R+685bkYGOK3NAktZda08xxeUN6sN55LH0rJ1TTmXUUDW22PgAJkjGea2dFiA8SWJWwdUSQbXOfl60pJJqwqd6ilzdD0PUsnTpvpXFyKB5n+9/QV2eot/xLpcelcbLysh9W/oK0MjmfEzY0rjr5uP0rUs1a28N6XbEYJIJH61VvbSG4kHmIGwc1cuJcw6eB/frtq/wkedB/vZFeMD/hLrD3df5120L36zSfZ0hMGW+Yn5t245/DpXFQrv8Y6cOmXH867gLBbQtLOpdDuyoXPRjzXFUglUb8jfBzbpaK+ohm1TaMxW/wCn+NYl/JcxazBJJFCJSpC4Ixt71rm+01EDJbSAtz/qjmsHVpbZtSt5o4XAQEY8k5zmlodzlNfYN+0F+6ZeKFDg45q+gnC/vwgxIu3Ye1QRXFmbaOSeNd+wFvlqyzwyInklcBl6dqUkuVi5pPeNjjfEx3FMd5j/AFq7pB/4lkGff+dZ/iFtohBPWU/yNXdKbOlwn0B/ma87K1+4v5sWJ/3l+iPGdX1nUotbvBHfTqombADnAGa6rRvEOqS6TAJr2WQMcHcc5Ga5PxdpF1oviCe3u9heQmUbTkYPIrrPC+km+0ZJPMEawIH/AN456V3VBxN8axex3v2eKXbb+aqFdvbir2n6vqfiG/1DTZrgR2cTEKVXkHPHNZtvEpu7iVlyBKqj25q/ol7Zwa3JbqNs0x349RnrWNOCe/c2qSio2tqaln4YsXEEGrXMzqrlUljGCAex9q0bfw1oFjL5ixuWXjPmHmorTVtOu9cTTprgxO0/l4xyTnoK1/FeiJpePs8kr7vuowycdzmuz2NG9rHBeVrlVbHRm328Fokf2lWjkdfvEYrxHxBDeaVrd3aiVZxF8iMpwQO3HrXqWmM8epwvIxChjjn2rldT8M6hq13cX8NqjxySNhtwB64rnqQjGVj6LDYWnXwkZS3POX1e/T5GmkVR/CTW9o17eXFnuiPnyNwEAyR7mtO98K2MQ2XchkkC5EMRyxPuewp+n6XdoPLSGO0tm4MaNgn6nqawqqly6njVYck+WLuR6h4XtrgLe6hfZZwD5cC/1p2hW9rBr0MFlZxxryWdjufp61rq8sbeXJgxA4QY6Cq9pCkevxXEbYcqQQB14rlhibJwexMYNyTI9Rjjma0SaPeHu1AGcc561zV35X/CRagnl/Osh+bPvXdrqTafDFP9lhnLSBcSrnbk9R71lzvpkiXMU9giyNO5Nyn3xz39q6qUHKnodiaVVN90cHdSldUkZeoIxW7qNtpttefaY7eTzniDKFPyqcc5rNudEnk1dxBmdc7iUGcL6n0rorxdlnGUgG7YAZTyFH0qZuzSTDF3vZl/QfFCWmnbHh8mKLnzQdv5+tc5qPiIa3q01tc6gYrOMl4hCnErehrmrqSe4yZJCwyQPSq9qu2+jU/3sVpSw0INz6nGmdSgRHGQB65opUjjO0kZ5zyetFbI0Z9V6Fr+k+IZ5IIIPmjXcd6AcVL4jFnZ6ZGypFF++XnAFS6LpFppVw728UMZkGDsGCazPiLC8mj26R7dzTDGelaYpwV3TWhjQVRJe0tfyPA/iPZwX/iHUb1G8wIUUFDkdOat+AoFTQLpUBC5PXrWN4kuW0XU77TrkHzTL5m6Ppgiul8E4/sm7XJb+LJ9654bJnQ2reZJ4c1Q6F4isL8Ju8uXYR7NxXtYuo7uNt3BPbHWvAt22+teSB9oHPpzXq0niLTrTy2e6dt3TahNdcTK66mxqet6fYt5LXIaZRyiDcV+uK+e7mW6n8Ralcw3qxefcM+Q2COa9QtNWtXa42xXDtLKzlhEeh6V5rBpcEfiu6We4WKDzt4LjGRnOKmpDayNaNbf3rEdxp5uJt13rVu0qjB8xiSK3PBumRxa3bSLqFvMiTKzFMnHP0rO1nQFuNdupLe+sVicgqHl2np9K1/B8Y0CR55ru2dDIoPlPvqVCSfwmdSom2lI9K+IdodV063Ntc27bXP3n254968wl8NagtmyhYXJ9Jl/xr0LxtqlhqWiWiRXCKwcnLqVHSuAntI3hAF3ajK45bGTUxjraxlOp2ZxWofD/W7nUZpkS2VWPAadQagb4f6nbY+23enWQYZHnXIGR6ir934G1DUtTna11bTzI2WWETncePTFaus/D/WNfsNGlhksoWgskjkS4uAjZBPY1pOSprmloZQcpu0Xc5r/AIQ22FtNNJ4j07y4sFzGGfGfwrY8PQ6Haa7pwTWXnnjPyoluQGyPU1ctfhrrkelaja+bpubkJtIu1xweasaN8MNdh8QWVyJdO8uEru23SknA5xXP9aopp8yNfY1WmtQ0HUtEtZNVgtxPdeZ80xmjCquG7evNYOvSyXmqxKo5nOQQegrtdO+G16rXdvNd6ekN5Jl5luATjPYVeuPhVFp7K+n3H9o3ONqkzIFT8M1wYvG05V7t3XoejQoTVFQOV1az+bT0a2luXgtx5MaJkbj3NW5fCeu6voVnE0IhdWZn85toGeleqLpOofZI44hDFsAXajLkYHrTD4b1CQ5lVpM+sgP9a8SvndSUI04Qty/iddPLoKbnOV7nmsHw8hNnb29/qaKYs5W3XcTk56muf8d6yJvEskUOTDZAW6L6kD5j+fH4CvbIPD80V1GXgCoDknI6Cvme+uXm1CeWQ7maRmJPckk16mRVqmKqyq1X8O3zObMKcKEVGn13+RoG6JAGAT3wK0IHygDDb3+tc3FOPODHk9cZrTS8/dElmAGBhjmvslI8Sxq+YAxQ+nBqHzmYDCMh6HJzn3FVhOfMHoRxSGU5ODTuBcExXB6Ed6l+1hAH3qqtwRtySay5JyBgmoY74RvtODu4GTgUc9gtc2JLnIwT+FVipmbAPJrNuLva4G5WYDnbkAe1XLSVhH5r8eg9aObmDY6PRZYtPkWLd/rOGz3Nb/2jyzlHII5BHGK4ETyNcKxbO08V08d0rRKTInQdWFbwkrWYmjsNK8WXaTx2l5OzwOwHmfxJz6+n1rtPtex/uyN245ryvTNPutXuRHZxNICeZMfIvuW6f1r06KGeFEj8+Q7VC7js/OvPxKipXibQu1qXBKHy+ydePSlE6KOfMXPQuMc1A6yooY3MuQeB8vPtTo2lk3CTeQBnDKMVys0PK/EvPim9wckzZP6V0/hwf8S6/bPZF/WuX147/FF4f+mw/kK6XQXC6Vf/AO8n86ebK9GmvI4srssXN+ZJrO23u9Jkdig2ycj3q34b1S1tIdTDzENKcqG74HQVjfEZ9tnYopZWUEDb17VynhbRbzW9chthcSLH952JPArznioYOlaa2R9PTwSxkfaOVjQ0LR9SXWb28IMahWcBjkyHPAFey+ENS/tyztJGkdJ7cGJwDg9K8/1bw/Z6RqlpAs8wL8lw5+U+tbnh69OieJkPnebFdfePTmvl5ZhCVeOIh/SO6pg1GjyXueh3SSrbIhnlbbcDBLciuWu9UjsrUXFzdtDuMu5wcE4PFdPqszRWDyqMkSBgPXivItS8daXHFPYzQySzKHQgpwrE89a+v54unzPqeHRw86k7R6GRc+Mr/W9UNvcRwzWhXETzKrSLz1BHQ1z/AIy0XTC898+oyWtxIVBDplM9uRzTNKtbUa7DPLcCJQMEk8Cm+NYXZL6MIbhSqNGU5yc9QK8qknLEKXSx6eLj7GGmh0ngSwlJayudQtLqyuEG/EuCj/wsAe9bq2moaXYtLdQRlILoHfuGGT1FeeaFok0txazwsYZ2Ayr8KfrXZa5NdaXpMNrcR7JHl3blbKtgdq6as4xmoLc5qVFVqsU3e5uWt6DngRx5J2DjH1q/b3oe4VTxnt6CuC07VX8z5sbffkk1saXq2ZJGcZy5wfTA/wDr1hJNH3EYw5bRR18mfOkKHEigTR+/Yipo78KiyxcK33l9Kxrm+KyW7xsu4gr19qZHeFYm3DYw7A8GpUrGSoc25tzy/aE3RttYEE5GTXAeOfBlzrc51TSrYS3Cpm6jTAZsdHA7nHXHoK6iHUkfgHDDr9KvaNef8TZSvRgVNaQqOLuc+JwanScX0Pn3Urdrex8xVw28KcjGK6X4d3kMmv25xtmUFT78da6z4waFZqbSa3KQ3N05MqgcNgfeIHfnHvXIeA9Me18WW7+asmQwwFPp7ivVxEI1Mvm2uh8LOThjIwT0Vi5q4Sz8MTXEJDSLeE4HXByapWWqJE8M1xCwA2ksDlh+FO1XVZpbO40+1055GSRnMgH3j6YqKfT7mXQ7e8WOSG6I2uu3OPrXnRp3SaRjUmoyaNzWNQW+8XQSwSDBWPkdqteIxLJ9nu5ZPMLAxk9+On865ywklk1a1le2dRGVDnbwcdTXWa7JZvpTLGf3mdy4Hcf/AFq9LEq8Y+hGEqpTevUydMu2hulIbGDXr3hy/DWSnOSRXhdvegSD1r0fwdqTSoEL9K8iqrao+jpO/us6nxTt/s8XGSBE4Jx6Hj/CvNZtbi1TUbK6hYx28LkEE4JPuK9L8QWMupeF9Qgizve3Ypj1AyP1FeFTNqGn+RHFarhz6ZxW+Gd42Zy4hRjK/U1/Es0UusnUUi2fZ4S0bgD5n965XRPEj2qX8c/z/aWIB9GrY1G6kNvcrOi4jg3FlGM5NcPLcWyWgaBHz5m7kV3KSjBpLVs86pOUnyt6JGtY3KyNclxyV4C9a0MwT2ixQ7gM/NubPNctaajKp8wRhjnHua7vwb4I1XxZJJdWy/Y9OhBa5u5B8iADJVR/E2Ow/Gub2T5rmSdjt/hf4ZktNPOt3FuJTKpFom/DEZwW9s4wD6Z9a9WguYrWMKpSNcfwrwvtnvXKWV5FbW0VvGBHFEioi/3VAwBWla6oqSEuSq8jDDBz9Oo/rmutKyKR08YaVcu2EYcHPWrAJGAvA9e9Y0N752DuHP4Va+1eXwQc/WpZZqbwUJHYinMD5YdOSvUeorOinJtCyFTlu/erUcuFUnjd75oCxMJAQVPzLjOD6Vh+KfCOm+LvD0+lXuTBNyjdTE46OvoR+oyK1SCCVBwy8qaSKZXz/Cy8svt61UWS0fKs+hT6R8TY7Wdis1rOI2U9DgcEeoPWq/iDULnTbbT5ICgcrKfmGeshNen/ABa0U2/xA0LXEAMV0DDIcfxoMr+YP/jtc/ofhzTPE97b2uooTHHGTuBwQCSeKTkri5JWbPNv7a1PULd1mlj8o/KRsFaugKq294oPS0kNaZ8Gw6VeXpuP31gsjrAfM2lvQmsjw/BOmqajaPgN9lZFyeOSMHNc84tz1Oum+Wjfucvq3/LL2yK052A8C2mOv2qT+Qrsk8HaPpjwy6vKmt+YhPk2khCxn/aPWrGjaN4be4toZknn06OZ3+zyNtZiRgAOO4PrWnMrWZjbqjgrHTUltYp/K2nuxbBzW/Y2N23gi9jkIDyXaFSzcYwawtRtNQ+3vF9nmQFmMat12g110WnX1r4FZL0fZpJZkdAeTt2nGR2rWpFQV0yaUnUfI0clrtlKmn6dDgNIkbBsHPVq3dCguLCxhmlkEzxsrKM9B0xWPHYjUr5LeZmQoCWZD2rrfC/hx9ZuI9OVpkhWKQho8FmI5VQemTWMkqkbPYqkpRm421JtIvGuobmRkCtvIwKoeHlnfWZywXaqkZX616FptlZ6TpmJ2sNNS3nV5DD++mz0ILetbGq2nhuXQNR8QQ6PfWtx5ZYz7Squ46bh2z64rzZ05U/aUqcfj2OuVJJU6k5X5NzzK8e7bxAgW3LwkqC2OBUV6+7xvYEYI+1xAf8AfQoh1+6uJiUtlKpguM9qrRy/bPG+nvs8oNeRnYDnHzCvUwOFq0JpVElaPQ8vFYmFeF4tv3jt9Tn02PWtQN03WfDDdjgjnt9KqW2t6PbmMCBVI2Z2k++/HHrjFQa9Asur6gGcJmdhuPasax0hxKXkkR1GQMk1tJtRcuw4u8lFdTpk1yxdUzbAn5N2NxB+Y7sfhjHvV3RNWt5dXt4Ps4+fcMhMYbPynOey8VyWoxtaQlredPM3bdg5AHrWv4WvYjq9pFIg88kfPngHB7VFOc6iuti5xVPc7rVDjTpa46Vvlf8A3z/IV2Oqjbp8hLZ/DFcbKcq/++a2IKj2Uk1uJoxuO8rtqhcTst9Z25GGR8MPQ1tWlx5dq4JACv3rR0P4X61rt2uoXUkel2nnGTfOCXcdiqenuSK0qzbgonPCkuaUkctExHi/Tz0xIP513xto7uxjcp5jxsxUFiBkk9cV2el/C7wpa3Md1OZdRuo+VeRjtU+oVePzzXTR+FtE2BBYQsno0e39RipqSUpXXYWFpSows97ni6yTtdiIJbO3okhBqK/0m4vx++sshV3DEpB3elen3ngXwzqbulpJcWF4rFVRmfAb/dPUfQ1zmq/D3X7c+ZG0d+o/54SMjf8AfJP8iaTcex1rn/mMy20y3jhQeXjCgYJzipZYo4I0EaBcuCcVVN1c2spguBDDInDJIxVh9QeaGvo5UAeaEkMCAjZrOpJKLuUuZve5yXiIbltz/wBND/KtHSU/4lMA/vDv9ayPELkLbgf3z/KtnSONItmPQLn9a83K3/s1/NkYj/emvJGv4o+DFj4j1ZL+91Cc7olXFqBtQAckluv0ryacS+GfEyaLbXH2iGOQQ78Y3jPBxXv0HiTTNS1AWExkINuG8kEguTxjiuV8e6V/aOn6VcQaTBA0V2qLKcB40AI2sa4qeOaqx53fm28j1auESpXitUcxplp51le3LsFCXQGD3xWL4O0+HUdXutTl1BA8FwIRB/EQT976Cri3Ms8z2hmTK3LEgN0wDWdpeh/2DfNdRXS3CXeG2DhoyDyT7ehr14yitH1POnGT2O8vNdfw7oc0N1p1i0k8paDauXPP3y3UVBpfj+fWMQ3kY8y3BbcDncveq/jexl1Cwt722QzJCMMU5wKx/CmiSRiS+nOBNG0cSd2z3xWLc3Vstj26dPD/AFTmfxGhqE8UV2jgqBIWdAh7VRtfECLZyW1mzIpY5zyfesu5CWlvbRukklzGXU9Syg9qdbaPq9vC9xBpN6tsoy8hhYgH34rTEQlrFHEq/LhuRO2pc2RIN5Chj7cmo7tAkW5ZA0h5yOlZNxfzR5CqWz95vSsHWfE72Li0tUVnXl3bnn0rzlSqTdkecjpLnUpGIDMPl6DGKnsrmJtRh2rzsJJ98Vymi6qdWmaN4wsqjcQvQiu2tNHli0ldSji/c/MHcdj71FSlybrVG1NuUkUtNmfVNQltfKV1idSCWxjnOf0qDV9NsY4NLnkZxLdSyGQK/YHg47Vm2l6mm3txM6s7NgoB61nXF557bnhU46ZJOK93BYaVSmpJ2QYutTozS3ZvWlxa6Lq815bTyLKmQf3owQR0xWlJquk6raj7VZNDJIPmaI/KR247VwTSMHZl+Unr3qRL64UbftDKPoK0nl0m73M54+FR7HS6j4Os3EH2NgEVGd8v1xXP6z4d+w36GCJvliSQgHPJ5zT4davrVw3nJOvdGGMj0rpNN1vTdTgv1l0pftbQEo5lwEwO1crwteiuZu6HCpTqPlW5zwhKMI2xuwDg0UBmlG92yQoOTRV2GfYcU0fnrGqfMRkcVy/xFvY7O1sGm3bDNjIGccVySeEvitI2T4otI+3H/wCzXMeO9D8b6Hp0E2teJUvkeQLHGueCfqKVTWNmKOjON8cwjVfF97NFKoQhSmR94YrY8O3qWFjdRvIA5jAAHc4quNI10ahNaSXgW4iAzhAy8jPWqcA137ebZ7tYwDguIxiohKKSimV7OTvIdb65LBdW7xxEzCZVORxycGvZLt1FnbHaMYxwK8fuk1m3jaRdTVih/wCeYFdUnhbxPJYQTv4lC+aqtsZTxkZrqpz5TCcbmjaapqkd3qMWWWNT+7OztiuCu1u7rUzKYXkd3BYhSa3RoXiKe/lsx4jQugyTtNc+r65pGoTQSakxk8vcrISAOaudS62MqdJJ7ly7spJGmY28rETqAdh6YrZsdFntjIFilZXnRgAh6VkW/iTxXablOsSEh0X7o6tXS6ZrXjPUpLyH+3djWkiof3QOcnFcsqqjv0Ozl5le250HjOLzNMsUWN8DOcKeOK8/vYnKLiKT5Sf4T6V3F5D4ytBEv/CSxtvfad0OAKzJvGni7QN8zahZXUf3fmhBzzjiqjXi56HNOldWbMbwNDIPHSSlGB8g8lT/AHTVjxDp02o6C10smZxYmPYRgk7jg5ra0j4k+LdS8QLp6Jp6loTLvMHGBV2TxT4wntnnLaWqeWHwIMnnPH6Vz4+spUVd2s1qaYOharo7nldnpF7Z6zpMU8bfNYkvjkZ5616B4OhaDVtEkePCKkzNkexqWTxB4ulcL9o01CY9/Fv0GOlWrDxJ4vJgQ3OnsJAcEwdK8WpVoVV7019x6qpVI6pFJIo55GfygVYbh8vvWlHY4ureZYwiouSQMZrLHxL8SpBcMtppzC3HI8oDPNT6H498T69rcGmx22mxGeMybymQABnGK5v7N59Y1NPQ6ViJRWsC+BBZZmupI1WXc0a5+ZvwrEutT1W4+ytpoCqSTICc/Lmrur+IPEensk0mkabcHoCqAkfhWUPidrCwQNFpmmIJiVGIQCMHFdFLAUJRbg02bU8TO/L7Nmz4Wj1eyEr61cGQ3En7tCfurXhuv2w0/wAQ6ha4yIbiSMfQMRXs8/i3xQ9h9ta00p4lcLwnIJryDxkbxPFmoS3sSR3UsnmMqfdG4Bhj8DXflVH2NSc3JO/byPPzKTklFxcWu5iCNi4zwCe/FWGgnaNmjAZB12nNZ5PPzHJ96kttvnxhJGiOeXBxivd9p5Hj8hdkvJwIQ4K7PbGannncorgdR2qBdR+1weTeAE/wSgYIPv6/Wo7a9MGY5AHXPQ1tGaZDjYkW4LMd7ECnfZnvCFtzvP8AKmSXFq/SPB9Ki87b/qxs9xTYkjVWyitF8y8lV5D1RDnP1oWV7iQcYUdAOgFUbS3kZ/Mf5VP8b9K6/wAHeG5vFutrpmnERIi7prmQZCD6dyewpuahHmloiowc3yxMOWTyYysfMj/KmeOT3r2b4e2tv/wjatcWts0wcEt5KnPyjvivMJ/Dq6b4+k0CW7gvUimw0sZ4fC56Hpj0r1rwMC+jT/KFxNjC8D7orB1HUV1saOHI+V7nSyEBBsCYz90EDFBLmMbYEc5/iOeKicS+SzJErPzhQQSfrSwf2gYhuiVGHbIrMBobUS5/0aHYOVJIq6glZF3FVP8AEMVNGjbfnbmh8KpqRnjGuzEeJLwDH+vOPzrqPD+WsrlQM7pYl/8AHq4/Wzu8R3eB/wAtz/Ou38KkJFO/HySxnmunMoXjSS7Hk4CajiJt+ZU8aatLpbG6jAPlhh90Hv71W07XtXuNJttRt7t4BK4jIMSAg/l0qDxm3n2iloXljdm8zb/CMjk10OkR6U+hwxtpskyqpdYkkxtIHUn0xXg42L9sodz7bK6qhQU3qkULjVNfY3qJqiytbuFDNGvOfwqomt64s8UVzfgbmHKxLnB/CkfxbsuriG20a2CxBZGYjOQenNNuvHepWV7DGum6fv27x+5B4+tedUoSm7JpI9GeKjLWET0aHXFPgSVb6YvKVdDKR8wx0I+leYah4imsEZrT7FcJ5askklspZs9z712un+L9curKU3VvZCJdheNYxny3UndWJ458L3dxsv7e2jW2nt4wqoAOcdcV6mEp1IUled+h4/NTddxnG11cybLxPcTyFZYbQ/uw2Ftk6mqmpePdY0+e9lg+yp9miBjxbrkHOKzodOnsr/ElxFEZUWNVc4wR71J4g0sGOcpEjNcRheJAQTn9K9XDQmnLnPOzKVFxgqVrjLXxtq2oXm92gDukTsfJXks2D2puoa/qutNImoyo8dlO8MIRAuBx6fSur0XwHYLaW9w8sXnyRRfuvtK5GDkcd65/xhYWmha2tpDhPtRMr/vAw3knH06dK5auJozvBasrLsPOFaNRmQJpEHyAlj6CrdlPqCofJil8xPmIXqw+lczr9/dWNn/o7NGzttaRTgqPQfWuRF3Osm/zpN+c7txzXPGi5q9z6TEZosPPk5bntk+rl4GQiaG4BDL5qbQCPerg1m3a3SSa4QTY5CnNeY6P45vkkSy1OY3tm3yZk5ZfQg9eK6K2lt13uYgOcc84rkq0XB6nr4PHwxUeaOjOg+1Xl1ch7Y7Lf+J34GK6TRr1YVecSbordT8w/iOOtcKs5eNXuZisS/dQHr/hWt4c1Oz8QahdWEwlgsrW1aeOSI4DuPuj3Xg/WinG8l2KxmIjSoy11adiBprwk5vbgnG7cXJPXpWn4cuLmTxFBHLdzSIGYFWbg8GsyTG1Tz/q1/nWl4eQf2/bMo+Ys2f++TX0GMSWFqJdmflVBt4iDfc4lJFOvOpmuEEjyY5OOM1rWjlvKgbJB7ljzWTB4hub/XnsruNJI4Ul8kABdhBP51BbaxuvYB/Esu0/SvMpRkoq50TtzXOlaIQ+JBGMhNwwueOlazt/pZiaI+WUzuxx6YrBecnW1unViFYMMA4PFbsOoQ3juWVo1Xn2ArizaNRyjKHRHZgfZxUubucXdQvZ6jJCR9xuPcdq6/wndNDdjB4NZ3iNYHmgnt/mQ5QsRgn0z+tWvD4P2pcClCTnSTe56tJ3ldHt+iyLNAu8Aj0rxLx1oeseGvEM0Aun+xSkyWshHBT+79R0/I969g8OyHy1GelWfGugReJPC09qYleeMebASOjgdPx5H41dCXLuTiqKqM+a7WWa8t9RW/uCI1UfOi5IGfSr2laHYTwxJFC2ouZAY0Y+WHX3FRQ3EdmbiM27JnG4beuPWtix8Un+z2jtpVUfdysIBX8a6KrVtzkWDnLRM5e+TQ1v57e30i6ilDkbBL9w19Fvd6Tpvw7gsNGdPswgSKMIeTnBYn3POfc14TbaLpbmW8e4l8+Ih33MQDzxXR+EDEF1WZJDIJ5EYvnvhqrD14y91XIng6lLWZvfblEhVwCh+9k9qItRZpw3OxeAGOeO3NY11MyTsDyCeOKkilIGa6mzBo64Xq3VmY3lYFiMBTgittNTRLI7R8sa4BzmuBjuSCDmtL+2VXTZYJPl3jhqTBHcafeiTTYmRl3N1UnB6gdO9asc/wDopDfeA3Ada8/066DadaLLEZYXBIkUkMMMPwNaVlrtvBqMFoHYpIu1mbqD2qCzrGu5pFgmikXywSsqkdR2oaYCVZEOCDWVa3JW4uLZhjB3Cn+dkcnpTCxX8d21rfeEnnnYKlrKk6sf4eSuP/Hq8DvHn+32g069VAqYkdXwOp4969x8TxjVvBeqWpQyIqCR0DYJVXViP0rxOKyttR8UC2jVbOGR1jTPAUd/xppX23KjzN26Gu2itrmkT310WRFj8u2AOOR1b8TWL4ZeC/8AENrJvCXOBA8CpuZsHrj0r0fxOYdO0YQQgCOKPauPYV5t4F8U6bpE2pObYLqkufKmPcentTcbPUbquSstjr9b8LXUOvXTm/iS3uFwEjUByfTHauZsbmHT5TayIPIYmKRSeFccbhWnqEfiy7s4rzRrK4nmcEyOV5P+7muf8I2Gpa/fPA8DPON/mI/ygHPOSelZ6PY55R5WpS0NS7k8xTfJIN0ETMm4ZEjqcVzUuo6lceE725vXeWd71OAeox0FdlNoN3a2b6dqNpNboGYbh057A1zgtJdL8NT2wmW6JuwVLf3cGktEdr9+zic1LC881pJbhrfz28pxI/Q5616hpOk6lZSzPayCBrZlhjWA5DFhjIP61z1noFpqGl2kkVuz30EjK6ElllLHKsPTAGMV7D4b8IX2n6dpvnKHaIPJIV4OT0B9cCqgnJrTQ1hy0lKcnqYo0hbnUfJVEgl02JBGrL8sz9dzevNdn4MubbULa8sp0laO+3JcpcybhE+MbFHpXB/EvUrjR7K2u7M7LkzBd3quMkGszwn4nLzXWrnUY7S5CmN1J+ZTjh1HrWjk4s4nNVdGzktd0ebwn4hudPvRJDLE5ABXhlz8pHqCKpaQxn8Z6YwJIN5Hj866PxbqWt+MLy1vbm3eTyohDGwT5nAPVvcmud0KKW28b6dDcIUljvFDKeoOa9KjNVE5OV3Y8aq0pqEY2SfnqdlqcDXOqagigMwnc8tjvVW00y6SeQsw2FTwHB71fv8AxILTUrxU0+NlWc5OAS2Cc5yO+R+VVIPFrrLGr2aMflJyFGcKQe3ckH8K4pWnB031PQinGamuhPdabHPI6hSqEglhjOMVnaXa3MHiCCTy2RVJYOMdgcVtWeuBhGz2qOF27vlXLYBB/MkH8KvaNq8d1fC2ltFkLRBQ5RR8wBLNx6/0rCNNU4SjB7o0qSdVpy6Ms2t1PeaLdNOXJUjG4g8VgytiNv8AeauhkuIJdJd7eLykLYIxjOKt6b4PvYbOLWNRWOC1L744pCd8hPK8dh357UsLTlTpKM3dhUkpSujT8CeFILSzGp6nD5l3Id8MTj5YR2Y56t7dvrXfrIm0SllkLYYu7bz/APWrjrfUWdcMfw7Vr2U3mxsYoGm8roikKPrXY0QlY6q3nM4/dsEA6gCrke1Ttzyepzk1zlpqUX2iOKEMhIywbt7VoQ3itcMWdR2GTWTKsaayCVWAOSppcgnrgmqFjJ5ck4Yg/NVncG3R+h+U0mIxfF/heLxLphCCOO/hGYJiOp/un2P6da8SltpbW6khuYjFPExV0YYKkdq+iUlBQFiMntmvPviZoCzQLrluv7yPCXGB95egb8On0PtXjZthZVaXtIPVHbhaqjLlfU8e8QsNtv7Mf5Vt6MQ2jWu8hV2ck9AM1geI2CxwE+p/lW1YMF8Nxk9Bbk4/A1rlMf8AYl8zixD/ANua8kb3/COvHr4vrWeKUOqTWtxE2Vbb1Wr93rWmaxpd4s97FZyTuqpFL2lU8/yqHwLoj6p8ONNktdQaC6h3zKoXg8n5a85+KaXZudLvprK3sklRsCJwTK2RliB0NZ06VGajBa8v6Hr4qvKN4oWz8L6lperSSXcH7uaWSRZUYMjfKT1qhZ+Uun2zmLEki43eo3V1Wj6zjwzp6RQ2d5IWIcSKysPlPBx7VQPiLSraJIjoGnlkOANzjH05rZVZr7Nzhtd3Z0GvfYTYPa+UqXRiG1IHKZyOpFb8GpQaboFlpNnaxMbVEZbhhl1fHP1rjW8QQa40l8PCdtdWcTpBLdRzMpjZuldCsG0YAwB0rxs0zGpSioRXK2engaEZycnsjM1mOWXT5zGxVyd+VGDnrWJpXjDXNMkD2+pzn1SRt6n6g11UqHaQRweK4LWLNbG+kVX5J3BcdjXr8IY9SdTD1tW9Vf8AE8fifCTcYV6WltGbWu6ppPiaDzJ7CDTdR/5aTQjEc31HY+9eL6xZNHf3E67TFvwCGByPWvQRKGAzXR33hHTNa8Jz3lrbxpe7BuZBjd9R619RjcHCm/aU9LnjZViZV37Gpv3ON8Cadomn3MOoakb6USQEFIYzgMT69xivQL3xN4ZPh+70nR01KOR8MRNGQgPuTXlIlaxtfJczhowQQGxtNW9Pv8y2sEQkHmozyMzZ3H6V89XinGTa1Po4xUJJEF8R5ox1NVCOtWb0/v1/Gq5Oc172Vq2GieJmLviGQsue1V24NdhpPg8ahbRz3Op29osgyFZhkD3qHxB4QstKi3W+u2t3IRnYp5P4itniabnydSI0JqPM9jkwcnFM+1tbbmU8kEVYa1aKXaWVuOdp6VDcwIsDMASaxr1YWcGzvw+DrSXtUtEacBbyiGXJ2Agiim2cjfZxI2VHQcUV5dja59exWV0ku8yyjHYPkVwXxqO7RNMLH/l5A/WvS5ZBECSwA968k+Nt0ZNO0lUJ2eeSfrxUVLcthxWtyhqgsotdvbuNpzOBHuUEbD8v55qC7c6jpsN4zQrFG+0RhcOD71x3i/U7m28VXUETsofypPb7oqzY6iJLuNCSWdctz+leRGlJ1YSvsa+0s2mLqBP2Gc+9eqFD/YVm2M/JH/KvK745sLgGvRhr2nx6HaRyXUSyBUTaW5ztr3VozjkznbKymHxIuJGZhGLfJx079a5zxNGqeJ1CnIa2U/qa9FiuY521prSWOWYwAKqkZyOteaa/J5niRBnLJaorD0PND2Jjua8tppMg3vfzIzyRfKseRuA9ateHr4Ra7e+U7OktyiMQOTzT7Tw7FNEj3V6kOHjfZnJ6Ve0HQrOLXdYi85vJhnilSTO0+prlrKPvdzeFRxS7G94kuvJsI8HLGc/e64xXA63qLS+GYQUjzI7c49GrsfE6afd7fsMpaVZMOGfOeO1cbqui3i+GYiIyxhEkpCjOFzyTWcGoyRyyd5O3c67wxh5bd2SNc2zYKryadA0R0WRg33oVzn8aXwxatFcae0nmBHsmYfLgHNa+m6LbS6DM2xyBAm3d/vGuPNY/7JK/c7MBK2IOZE9s0qv5yYEGCc+gqtpOr2d1q+m20NysjlXO1fStifQNLs5jDPqSwmSIkKE3HBXk/hWJpOi+FNK1TRptI1qW/uWDrhk2hlPVh+NfPYbDxrUpT102Pdq1lCSijlPEd1BDpup2kTHztpdiO3zYxXRfDi1lXxDYXRB2/Z8Z+qGsW5sNFvdTvmXW7Yb4ysm8EBCGrsdIvk0mw08QXdmSYlAAb5m7ZFe7NTpwhBbhTakpPyLmtTLb3luJQdpYHHqK4O7tolaEQp8vnuy56gE9K6zxDY3UvigqbmJkiwAryAEfL6Vz+oaXepNbIjQOUcs+2QdD6VrhMKqCfds0pS57SGW91LLpb2sRyZLsKB+Of6VQ+Lfh+Rrm11ePk+SsVxj1AO1v6flWv4T0eW41KFJMbWvC4wRzhTXU+KbFJreyWYL5c24N78HirpSjTrcsfNk4mDxUnft+R81tG4OSO9MBIJq3ODbTyQtnKOVIPFQMy+hr11Y+bejsLDE0wxuVEU8sxwKnUWsF1iYm6jGOYyUB/MZ/SoIpUUkMTtYYPHT0NNcqQNpJPuKpWRJPOIhcN5JJiPK56gelOSZIcELuf3qqFY8U5vk28D5hmr9pbYXKXI/tWqTBQen6CvV/Bt0NEt4LGwUB5Iw0sg6sx5OfoOPwrh9B0/7Lpxu5VOZW4A67a9D8DafHdXskgXIS3dxnjtj+teViqrnp0PcwVJU48y3OY0DRpD8SIpW3MpeSWQn3BH8yK9R+HqgaRcIhyBcMpPuABWZa2kVlcXN7jG1CxP05/pV74aEnQblhyxuGOPwFdeFk503J+R5uNioVIx6u7OquFAAA+duckqKqk3akmGKAj0ZgDVop5cgEzY3DGGelVY8lQyn/AIHzWjVzCLSCECSENcBRJ3AanCOIBmjIyB2bNMZ7WJsSSBG9C1SR28YiYxsSHHXNOwr3PGdWA/4SO7JJA885x9a7nRraBtOvnhlcpFNGVJGCeD1rgtXyNcvB/wBN2/nXdeHAToWpjP8AHHXqY1LmpHz2Ff7yfzMLxZOE0CF4txEsrRPj0BB/wqP+1J7LTUNuWDSo0eR6FTms/VdW0668PNZLfRfaoryVjFvw2Nyjp/npWnp+x0hXAP7mY8jv5Zr5nMmvrKsfdZVdYPUxLNne/uEZ8mSCPcSPRa0bmyh3WMzvmQ2+FX1BB5qaBI555y6AEWcG0gdzHU2pW/lRaNnAb7MP1BqK0o2jFI7qF+Vj/PuIoJJA3BsYcgH3Irode1C4XRNMjaUgGIDAPbIrlbVX+xu8h+9aR8Z/2q2fEkxaGwUkkCAEf99V6eAherQ7cz/I+YzqUlCs1uor8zKSyjvtUV2c4lwhVuV+uKxtd0VtOu5II4GhDRPjAO3861Fcqy46itFdXkMIim2TrnpIM19Xi8E52dLTyPj8vzJQThiNbtWfYoaLYlfGelq5IVbS2wQfY074oaVYXGmJHYIwvopJGLd3A5PPt/jXQaXqFpd6rbxgxxSKyBQIvTsDUmqeH5Lm6inN7GH8ychSh+bJ6fhX5jiYSw2MXtHZpfqfoVCqqlJzpO6Z4I+vCa3FtfQ73Rh84HXHqKZnRpuflU+hyK6z4oeCv7KMGsWUS/ZpQEnMY+VXHfHbNeccD617VFwrQU4MmeInB8s0n6m/btpVtKdrRcjhmG7FTnxLBCuEV5mwO+0E4xXM7gegqza2YuQdsyK45CtnmtHRi9ZO4Rx1SCtTSXoakOpXmu6jFbSkrbZy8cfAKjrk16P4Z8uC9UtiNZY2RFHTCoSB9BXN+EdFSKQyzKBuxv8AYdcV1n72DxBYpDpc32aOORmZEPzFuoH0GBWVOPtqyjHRIqtWdPDynUd5SLL2itDu+0xD5Ixg5z1q/wCHYAfEVqIriJvmbv6g1QupIxbM62kwLLHsjHLDB6Gp/DpZfEtmzWUsKgtkup54ruxkrYed+x8/hlevH1OKg8MXUPiiWZ7mzcEyJtScFuc9qePCD2F4ivexFw2QF5Oa1Na/srTpzMunqGkkZi5yOSaz4dW0+TUY5p4mUADPlyY5HfmvJlObiuU9V4fU19IGpfbRCbvy4MZfcMH8KguLrWre5aGG6aRGbBZlHT0qTXfEWlyaehhbZKDwVfJx71yTX7pemd2nbCl8HOCe1XGcqiXMjGeHcLtHZasIXsbaOJpHdQTKZABz7YqbQ5AlzHmsTw3b3V/IPtd1uTbv2jls+lbVpH5NyV5BViOawvvE7cE3G8Wev+Hj+7U+tdYvMdcN4UuPOhQA5NdzbgNHgn8qVKDex3YipGO7PBPiNoy6T4nu9iCOK8XzkPbn7wH0OfzrE8E6GmsNLD9o8m3hPmSyLgnHoPevWPi/4Z/tTwuL+JWaXTyXOBk7Dw34Dg/hXkvhd/senyJD8pkmAJHetJ0lytNasxqVJOl7SE9Edw/hXww+nz+XqF5aSykIWuFBDD8Olc1avbaN4rv/AA9FM8g8lJVdgBlxncvHswNO8WXDDSDHFeZYMCR6+1ct4qvLiwkg1GJQlzbShgD39j7EcV0+zVKSRy0q88RGSk9jrZsGU7uT2PpSEMMYHFZuja1ba5ZefA+HGBJGT8yH0+nvVqW4eHdtPQVrsY7lyNhJ8udpqwLYLbtJeX1vawKcFpWA/mQP1rkta1JLPSZ7yfLOnyoqnGXPT8v8a8zvtUvdUnEt7cyTsOBvOQo9h2q4q5Ddj6A0rxH4Xt4xazeKYo5UYmPZIrRgk59RW1b6BqEjJqdneWmoIeRJE+7+X9K+Yi6M4yu1cdB9K0tI8Q6j4f1RbrQ7uW0ZMZ2t8rgdd69CD6Gm4i5j6PPiKaPWoo7qMxnG054/H3FaI1FJpMRuCfSuOsvFlr4q0zS9UmRYCPnlXGdsgOHUex4Nb0GpWUfmmzQcfdyOPY1Fi0zV1Ap/whGuLK+ySe3wX/urkAfma850iaDUGaytbLzpkUjbszkD+LNdxBPaW8sOmaqTLNqbg+WOGSMfMG57Z24p0MtvbX11YWgia5iYxllXbwPWnCzlyp6nXSrOhDmte54p4j1XVdKvZLTzJVt3+XZKMhfpWNodm0HiiO9WEzWlu28M6/KxHTP413Hji01pbhlnsUuY2OVMXzGue8PadqMumzzXKSw2nKRg8YfPcelaVn7pyUJqda9ranUL4k1TWNctreG+MMlxIsSkHG3J7D2Fe2af4P022tntUvSryoSWjAUu+OpPUmvA/C+mraeM9MkYtNKsuRgdBg84r2hbm7hklmnOyMfcB61jQlyq6OrMH7aXK9kctq/iOTV/Dj2kwkV4roRysRwWUEZrlZ7RJRhyHGc8ium1fSJNVu5ngmRUlbe0XQ7sYyK5WS1u49YGki2uGuIhvY7sh07HHavVy/McNh6Lo1obXtpe58zjcpxk6inhqmjtfW1jtNEGn6boEAdN5YmSXA5BJ+X8hXUWPiNbbTpprK8Fw0Qz5L8nB/WsDwxNepeul7Z4hMXl/vABnnpiuji0XQnWfytMH2uZNqNFnKn1HpXkONPFSeJXNCV9ulul0e4pVsJy0U1OKSvfv11PMPiJqtr4g8MRvayGO4jlw8WMshx6eleVRSzRX0LNbmJoVCmWME7j6nPevTvFWlwaNrc9uLjFwURsHqrE9K5t9Tv4Z2gl2nHZlHNctWvJNo9KjhqOI+DRnU+GdYeLTgt27yncPmY8YP0rmbQif4qW7E5D6hn9a19ElV76D7bujt3PzCEAMfpWPpnkP8UoBArmIagSjSH5sc9ccV0ZVJOVTvY87NKCpOCvfU29StjNeXapgs1xIBk/7RqnNpRUFndUcgAAMMH8a0Zg/wBukKqX/fucDvyaq6iHPlobK4KYBJSnUnUjUtHYUYw5LyItPZLUNHIwbzegDZxWx4ciEPiJIjIGIR8YbORiudNsUaNvLlQ4Bwwxxmrfh+eeDXb+9bkW9tIwYjvxWtOUpN3HUjCMU0j1vwPomnS6wltc7WiizMkbdHfjAPrjrit7xxcb76C3DZjiX5h/tH/61edabqU8+hRXnmMsxY4YcHr7Vf0rXF1u1uEaZnurWQRybzlmB+6/0PI/CtkrGS1JhP5MpVuh6ZrSsdREAOQSrehrKkj+0Ax/dkH3Se9U0kltpTFJkY9+Klzsy+W6Ort9QK3TTKee4rV06/juZ40dFd1YsMjkVxqT7SGU5zVyx1D7LdCbBOARge4q7pkWOp0nWoZr+7tp5PKEv3WPQEVuxXWTuMqM4x9xgd2Dj+VeSXuuPaXSpZOFmcAGVgMJnPrx26/oadb69c30x87VWlLZX5ZBHExC5+6MDHHPPU1lKWpoonr8jKkrZXlTuX1GahnWO7tprSXDRzIUYH0IxWDoN1K2hwJcN+9WMpy2flBynOT/AAkd6ui8RAZpG2Kq7iT2xVW5lqS1Znzz4tJjubeHHK7s/hxXRaHA95p9lboqs0yKgV+Ac8c1zHiq4S71RZ16SGRwPYtmt+0YxeHomDshEGQy9Rx1HvV0qEaOHUYnmxqupjJyfkdzNpmseCtJt9RjgthZW7bXigfhQT6GvNvGeu+G72/W7mtn3xZ2xyOWCAnP3R05rHi1rX7jT00W7up96SbVSUnOW6Ej15rtNZ0CLRfh9fWFl+9WQx+a5QbpCXXJJrz6GGg5TqJ27n0dbEckIKceaUtvQ5W08V6PHPCkDymTO5Y1s3OSRj15rJnm0m51ZpA8xlU52eSwI/4DWzf6hP4W8fWdxLGQAgKjGcIRiuq0a+sP7T8Q+II4ScW8bs2OwBJxW1WEVGM4SumY0K7c5RnTSscNYeK9M0awvLGC4lQXcyyS4TnK9Bg/St2Px6slk07xFRkCMMvMg7n6VpjSvDd99o8QedA8WrQYEcygbCBzj3zVKy8Px6pFd2gultVVI0DDAbGMnFeRjYYe0Z1Y3Z3UZVZ8zg7I09F8SaZqFjM15HfrcJIVQQ27OrrgYOcU4694UnSWK6vJoHJKMssGGB/Gsa61bxLbXCwaTCXtoFCIVI+bA69amttNtdaW6udYjmW5JBbylBKuRzXq0cnhh5xq0/db7Hi1cwlWUqbV7dyWPS/AzkumsXr/AO7HnH6Vs6dqXhXSYGS31SdkbgrLFxXJafFD4XivLibVI1gfBRDjeceornr/AMSjxJq1hBYyEEvumwMDA6fWtsU8YpcvPeJjhY4eK54wtI6/UNH8CavNJONVuYiRh/JXK/yrMsNI8Iy62ILe+uClvBhJdvJHfj+tZXhuO90rxZeKVP2Fzkgjjn0rqdSsY7e4WdAMNE5BA6ZFYVqUpXU5as7sMlUScNkYmr2ng60nUR6tczbvvAwBsVnq/g/ccyXRC9SIMVkX9vJIVaMcIrM3OKk0j59L1LOMlUGT9abc6EVGMmet9RhUgqkuvka5/wCELcEG7vB6fuqoXcHheSWOGyubpWYjLypgKM8n3rIYymURIm/nJ+lbEGmBtDkmkhxOswCkjkDFZ18ROEdZMcsupQd1a/oX18OeE23Mddmz2+Qc1TudK8PKhi+1vNGBy64BrYs7BLkW/m20aJCvpy59TVLXdJt7fTb5ol2cKxx0614tPFydTlc2/uNazcYWTI4D4XSARi/uYu2flP8ASiuMkljEgIJIU80V7fsp/wA54TqQ/lO7bVNUForQ+I795nwVRLgsR659K6fxNpkbfDXTdRvLy7u9U3RyM0zkgIzYwBXEX3h/xIk8UtpaXDCP5sEqOe9db4xvJ4PhrpOZY/Mfyorm3f8A1kbqcgj2rrrcijZNNmFJybvJNIp654XfUfEuly3CSwLqShUcjHCjrWhaeCLzSNOnSS2jeUybhcO+CFHTAqLSbjUvF95YSXiXrxw4hRYEICJnk7q9Ol8FaPBKvnR3V2uMgySFvzrgiorWx1QgpNts8e1HTJ4bCabzImjKk8NzWlqnge3t9Ai8SXV2JIXVXHlv/q2wAAa9E8VaP4es/BWqyx6PGHjtmKsF5U44NeXz6FqmuaGlrHpt2bWUK58pwA/1rf2tyJUUtC1o1nb6NBPrNrt854WZjI+5WyPSuKsLw6jqclwwAZk5ArrLH4b6wbebzrCZIVX5fMn6AD0rA/sxdK1gxK6MJIN42NuxntVqd9DDkszvZNZ05pUk8i0mkWGMDMm0g47j1qta3+zU790SF45WTIZgQPl7VpWfh/R7iygLLbtI0a7iWX0pNO8P6TD4g1C0khje3VEcDIIDEdsVzucXfQ09ky1b6miSRypYW4cOGJVQag1/U5pPDuoNtMbTROvyjHBPStM+GNDAO22RT7ZrJ13wlZNotx9jYxygZGC3brWUoQqW6GsE4dEyfw7eTz31msjyeXHp+xc9Aa1muri78FTpHI0bLGibhx1asPR9EuNNtLK/E0qiQop3ZK8nHeursNJ1KOK+to7hB5mGiYoCFGemKuuoyoOCe1yEpe157djz/T/BvkePrO5m1LzbKOxaOVpJMneQR/Wqll4Rn0jX9HuobuOeztleEneM8kkYFel/2Pq8ed720hPXNuOaxdetb6y/s5Zo7dUkuVU7IgK891pKlyvt2NXTalzHkl14K1mOXUCFif7WGCYkH97PNdW/grXBa6FeKsSwR2yB8yDqp5x616CumPKCBaWLNg9YiCayAYI/CWmx3MILW6SgKyEkYY9K7FNSafYvnnG6XUreLfAWqap4mk1G3a2EUiIQHmCn7o7Vyy/D/Vn1WCINbO9lIJJAJ16N0x616NqS2l/LBMdMa5neCMA8jd8vrXN6RFY23jrUk1LR5vIijjYRFSwBOeeK3VSMny31OinKpCCloM8I+Bta0q9tZ7iJEVLp5GPnKflKkDvXUa34fudSh0827K4ti28bgOf61HqureGptNurO20SSOaSIhJBEw2nHHNcXq1jLqOj6GhmuIpIQ3CZ5571j9XgpuonqVSxFXnR538RvDkuk6ybzA8u7JYgHO1vf61xZXBx+de26z4eTXNMltZd8Vxv3o7A43YwM+3NeRajo13pt5LbzxMrxsRnHX3HtXoxdkrnmVVebaM3FL0Y+1StayoMlDUkGnzzEBVPNPmS6mShJ9CuXqzY2jXNyq46mtCDw7PJyV/Cuk0jQRakMT83risZ14paG9OhJvU0rK1PlQxsPlQCugsp/sDedA5iYgqcHseMYqmqCKLcf4RUXmFgWZsKOSa4NZPQ9RS5Eamq6yBorwKcSTDZn27/AOfeuj+GjCPw7IWU5M5P14FecXMoubxOdqD5RnsK6zRfEVjoUCWU/n3RVt4liwBgj7vNfSU8I6eGUIrVu58jUx8a2LlOTtFKyPS7lopCpZN+OmccUxUi8weWI8D/AGa5B/H2kNn/AES5OeoIWksPF1hO0zW+jXMiRKXch14H51k8FiVrY2WOw7+0djLbwy/O8SM2OSRnNPVx5aqsbAYx24rk4vH+lXSC3g0+88zBIUbeQOfWqSfEjQgvlyW16mD6D/Gk8NXTs4mkcVQaupHKeJLGbTdfl88D9+3noR3VjxXUeG53e2u4AnyylTuz0IrlPEGqQ6trZuIXZocKq7uCAO1dR4bJXTLx17TR/wAjXXjLr2XN2PIw6i6s+XbU8pu9IMevyTkBT9pmZiT1Ax/jXfWcwijiboPKkH5oa5nWra4uL6UxIWEUk0j4/hXKgn9RWhqUslvpNuyfMS2zH1GK+azCP+0RR9nlcr4aTZq6baXuptdJaAZjgt9xzgAbMVvtokuovpkJkiR4IljbL5JwDnFUPh+v9owamG3xD9yuOhIUEflXomj6XBbGPy0AbdnJrRUIztKQpYqdN8sTmv7CsYvD8wWK4eeGAqXcbV+XJFbthp1lqGi6a8yW7M1s2TICT14ro/EkIbw3qBIwBbSH/wAdNcjpWrW9voGmKZIy6W+1kLcgmsMxVeFOH1Re8n+jOWm41ZS9ttbUvTado0N1bW0i2SzzsPLGw/NgcitV/COkvIWMduAH/hi9q57+1LabULa7nhjBtclCHGckY71oN4wEaMwg3gHd95QT+tYUsRmns7TaT9f+CRLDYO91H8BmqaLpejra3CIPM89UUrGBjNSWFoL+0MrspKzPsO0cc4rm9X8SjXbPZPa3VpHDKJAdoyxH9Kb4bvDeK9vYzXzKrEtIwCImffH6UYeliq0PaYqceZd7PQmThSly0ovl+4veLdDhPhq6jlTz45CFKEYGCw5/DrXz+nhu3d2ypxnjmvom+0ae8tZYZNTvGSVSpG5cY/KucHw4t0bK3c+PeNTQsXGmuWUrvyVkdsKalq1b8TyO28K24c7lZgfWtnTvC0AuUaG23yLyMDJr1jS/hkt4/FxPsHUiNR/Wu80TwbYaLGqxRFD/ABOzAs31OKh4xS2bOhRpx3R5T4U8ORXccs8reX5ThVXbn5sZ5HtWvq/hu/v54GOuXqIuRsiQY+pxXo954Ss5xM1hdmxnlO9iqB1LYxkr+A71434vsfihot+1vl7i2P8AqrmxjARh755U+xrtozSWjODEyhJ3abNEeGb6WOS2tvFFxG44bKfOv4dapWXhrVdL8RWr3OvS38ahmZJFK44xnk4p2g/brGZtQvrbVZ7+aJY5POIIGPStObX3Y/vNHvHx3IBqpN1oOPcmNOEJKR574r8P6jcjK3lmUiJcnzSDgdsGuMguIy+GYA+9e0S68jnb/YEz+zJ/9aojqKyBd3hKFk7kxj/CrjB2tY0U+V3PGbvUEhuotkihlbO7g4p93qb3d3JItyxBYDK8Ajp0r1S4h0qR2b/hEYdzdcxn/CqU9ho+CZPBsf1DMKtRsrCc7yuzkrNxpGo2t3HLKZsgBmfI546Vv6bLczzTvdndOszBm9e+f1qvff2WRk+HZUZfu4kc49Kh8PNfG/na6iaOOf7ofqCP/rVjKk9yo1I890j17wgRFbgk8t+grthqAhRNiNIz/cVRkv8AQf1yBXl3h+8la5e1VsIwAJ9MnHXsa7/RLpZLMTBcu67UHogOFH49fxroUVFWRwTqupJyZqT3ois9+pXNpYxygr5c7qwcHqD0/SvGNQ0a18OahPZ2kSXVlcSGS3k352j0DDqB6/nzXs1vpNgZmurqCK7un4aWVA2B/dUH7o9h+NcH490N9PnS402KMWsuWe3WIIEYfxKQcZ7dBkd+BScWy4VOXTozgdRsIVtSGtC37wFsSc1X+IUUWp6Vb3sMDRqIxHLkfxDkH8sj8Kn1TVkjgdZmKu2CMDkGr1vp83iSKTSIpEQvCJgzfd3AHg/XpSqXsjanywnpseIrd3Wj6p59pK0TjkEdCPQjuK7PS/GtnqEPk6iBazkY3j7jf4fjWd4m8HXWlWryzujSqW4Q5A2sQVPuMZrjgccVtG046kTXLLQ9RvLO21e1itpSJIiDJlW6noDkfjXLX/g14Nz28/ygEhW61zkF1cWr77eeSJh3RiK1I/FmqiPZJJHMPV0GfzGKfK1sybp7k0Hg7U7iIOPLQnsxORVyz8EXBnMd5dxwJjczLknGegzUcXju8j+9aQN9CRT5/GctxFKTaqhZNg2yZx79KPeFodl4d02zsbNoLe6e7g3sY+SMMBzkYHtXSxeKdK8LWYkumS41BnUw2q8szYPX0XOOT+teNW3iHUmjhsradrePdtCxjBOTk5brzUmh2r3ethgJJZIVMhHLFnPCj1PXP4UPRXkVFczSR1+la/q2ueLxrF9Iz3jqAAOBGgPCj0AFTN4h17T/ABFNd2zLcPdyu8kZ7DPr2qc6Lqej6cb0adOzORvZU+4uc5PoOgqe6hu7HR5rq50eUTKQQNhJwa44Sd+fqzuxMoq1Loixf6brV34iXy7sov2cXBXfnAz0rtNJvLPxRqTaZcQ4SCASzqhwQB2z7muJ0PXLVdCublbKS1uNu2aW5J+7/sjFb+h6ppfg3wdeeILydTqOqqMLwdqfwqPfvW8J307bnn3alodXDqXh/TTdf2Vp8EMkC/vZD8zKPcmuV1r4iWBVmVnuXUfdiXis/StZ04eCdVmm3JqOosWSNh80qY+XaO9cnf28Ukj3EMLwSWkKP5ajqc9CKynVasjqULtmhp/i+XU9UC2qXEMxkA3EZUg9sV0Wpz3en+IbfVJJ0ingiaORGXBdevSsjw3NaXm/Vr24FpLbSxvHCyFfMOea1fFmkwanrL3893a+au2OE+cAGXOTu96ydZJ80lbyNadCXRjNO8dX1w0t7NbILWEHeFJLfhXV6b8Q7GxdbqO8Ns5GCJFxXnFpp0O+YkcrM2NrHbx/OodRWSYKJQpYk5KrgYzxUTryhJqI6VBVGk+p7dY+PvD/AIh1OCC8g0zUJn6ExAv+BxWtcadpN5qU3h/UdMtpbSQboJPLAdARwQ3qK8J8Jy2GleKNPuLwbIxIF3DsTwD9Oa9k1G5mvNdvbi1k23GlablUJGHPLBv6V1U5qrG7RNeh7CpyxZ5DPpV4+vPFCrKmnTtGc8FiDjmsLQmK/E2DcOVvXBH4Gu3s9SkSxk1LUGZptSkJ3AdW7muH8NL5vxLhzz/prn9DWuCw9WlUnKUbRa0OTMq9Gq4qEryT1PVJtJlZnMM8KhskK0CnBIwOfrzTG0y4w2IrNvvY+Ur2G3ofXJP1rjJPEGuQeIL+JdQ/cRzuqK6AgAHgdK6Dw94h1C/1Nba6EDRlGO5FwQRXRzMn2TceboaE+nuN2LJGHzbQsxBxtG0f99Zz7UlstpDcSpPE8Z2bT57DYwI+bHrWH49m8WxXFi3hmKSVAGMwQA85GM5/GuM02Ua1riwahfSfbJpN96s8QVYZFBART6euKmcmkTGN2eq6haxQ6UI7dFiReFCDAX6V5dc6tquheOTqGkQNclbVTPAB8rQj198jINd9YyvN4GsfMYuQAuR/EASB+grk7p/7O8RWkigbbi2aCU+uWOP1qZtxjzI0pQU5qLOy0PxTpHiuzWe1dlcD95ET88Z9x/XpVyeKSPPBdfUV5d8MryLSfifNpkqqbbUFktsEfxffT9Rj8a9pm0to1zbysAP4H+Yfn1qkuZXB+67MxLacBtrdDVwDDZB606TTZpOTbnP96Mg/pwaYLO4iGHBA9WUilZoejMbWLy3ub0ywBopEAilVAGDOByAP1/Oks5I7GcTs8sTcsQIs5XByOScZGenpW7Fp9kVkFxY2UglOZH2qWb65qaPSNNZHC2cc6sNoVyGAHpz2rJwu7s0UrI2tKv45rS0e3i8uMqzAYwSpY9fer8VqPEAurV5GjtzA6Fh/eIIB/DrWNYxybUtXVLaJV2RlRwg9K6uz0meHQbqO1cwuYnMchyCz7eCM9BnvWt9DJ6s+Zdb3Lq6R5BCxdunWuvgbZ4bViM7bcn/x2uW8WXlvceLbx1TyCZGXyyMY5zgV1lsnm6KkRBO6HbgDJ5GK65P9zE8ujBxxU0zzrTdSmg36kr7JUferNztOfetG68fazq9stlNqcckLOpKKgGcHI6e4pmh6aj6oNPnX5PPKOG9qteL9Gs9D1SyjtmAW4wdu0fKc+orxknaTufU4iShyK3QZeeNtWuGRriaG5MY2LuiGQPTIqCbxVqFtpFxHuEUWoAiZFHUdKoLq/huNDHc6XOJ1JDFX6+9TWMFhqs9n9pSYWjTY27wCEz0J9aiVNU0nfQ5VUc5NWKltrL3dlbWCowhti2zvjccmusuNQnsdedFjTb5OSxb/AGKytT0Wx07xFNDpcbi1BG0O+4jjnmtHxHboBd3RQnZAcYPXC1zzgqsklsd1BqFN3PN7G8uEdlE8i89mNdTq13NDpdj++kXzELHDHnp1qn4G0Gx1i4uGv2cCNQVjVsZ/Guv1rw5Z3WlPPI7RW9ohRGB6dwMd819PKuqUoKSPmPYe0UpRZ5RqVyJnGxmY9+a7DwNpQs7k3csqFsAFf7uRnmudtdLuPtsUsdnJKEcNt2nnBr0e7tormS5urO1eKGaNS8BXDA9DxXHj5VI+8lodOE9m1ytk1pd299cTx20olaEbmKnirV3NNJZqGz5aRvg+vSuT0G2i0fxL+5LrFcIY2jPXJ6Dmux8QNNFaLHHGYFiiYsrYztOP61hLEuvFJ6u/3HZh8OqFTmjorfecvH4a1rXbZpNLtzNGh2vhwOeven2/hLXdP068t7jTpkmnC+WvB3YPOMVz2tXV5ZrbyWd5PbkryI3K5/Kt201O+l8P3Mr3c7yBUwzOSRzzisMZGpB8+lmepRxql+5tsPsvBuuxsZG06UNjpkf410uk+H9SljNm9rI05fzNh64x1rldK+23Vz5k91OY19XPNdUlzKYcrK4K8Bg3IrxMZXU7x6nTVm5M2P8AhFdbTkabPj2Wud8Uade2+iap5trKhhRfMDLjaCRjNUr7UtVjfCahcKPUOaoatqk7eHHFzLJO8j7WYseRxjNctCh78ZJ9UctSb5WmcUyqcg8c96KHJMrHHB6UV9ejwz2e78T3y3BgtGtNRDfdMH3j+FZHiixuH0yC61J1817iMLCg4UZ5z71ieBtF8QaBrZur3R5Y7WRCryZB2+/WtvxnrunTWlvbxXAeYTo+0dcA1zRpqLubSk2jv/CutTabKbZFxaBcBP7taes6vIyect39ljxyxbivMbjWtduIZf7IS2t0GMys4ZsfSsMeHtR1Scvq2szTKTny0bC/lVtqwrO+h2niTxfaS6Bf2H9qefNLCyhVO7NbHh/WIoNDtCJ/mjgX5SfbpXFz6bpunaBdpAFDmFhnHOcVvaCdulWTRbN/lLyVznisZyVjSKs9Tbv/ABTqNxaulpZyYIwT7V5Zf6O2ja0zvK7i5iLqHXBXnpXqUetXVu7q8CSNnG7ZxXD+Pr+a71uzMkQj2wtgAY7inSd3cVRaXMYfD3xNLtntrq3WOQB1DE5weauaX4W14XbafKT9ohlWSZ4n/wCWZHFelaZqcbaVaKyv/qlHCH0qjY3Mv/CbaqYQyqbeEEY+tKV2mhqKTR59Np3jqzu5DHBfeWWJULNnjP1qX+1PG8IEb29+IzxISARt7816x9onHLK7ewWql/qt2mnXf+iMAIm+YrjtRF2srDcVueeyeJfFq2YjjtruWzjA8o+XleOldTofjDXk8La3fX4njvLOJCivDjv2HeorPxRPbaNbWWIzFHGpIxyR1rrbfUW1aK6eaGMpJAoRUPbPel7VSk4GaOCt/i3rEpAknVv9+2IxUetfEO/v7jToWFu/lS+cCqFTkCu5XR4M5Fmoz64rn9c8M6fBqVtqJiKXEk6J8x+UD6VzyoPfmZtKbsYsXxr1XrJbWy7TnBRhW9rPxCutK0DRY4LWCRtWtZJTuUnac9vbmtk6Jbzgq8Nqy+yCsHxNp9lN4QtpTGPNtraXySOCo3449q0cXFN3JcrkF78U5dNsdNSyt4LhFgVpZN3KHGCCK5nRvitdweJ727aLz3vNqtv6ADoAa7Hw14Mks9OC3T27pMgLReUD+vrTW+GujpevOJJIgzhtu8YH04puMW+bqJc6S1JJvirBbxrJLYqVLYJByAfypLz4lWWkWkF/c2kQj1AtJGGzkAcHGBXQz6dYfYliuEglt4huAaMYGO5ritY8RaWgMVrp1reCEkQO4DIoPOQPrXVg8LWre7FXZniMVCguabsJJ8abSeZYrbTUeRzhRkkn9K5PxTeTeI9ba9liVPkVAi9AB/8AXzSXGrXspIbywCc/LGq/yHSq630qHmNT9RXqzybELazOCnm2Hb965XXSFkHzqPyq1HpQQgqgH4U5dUmB/wCPdP1ra0qHUNQIYQwQxf3nHX6c1zrJcU+i+86nnOEit39xVtdNY8CMn6Vfk0i7trfz5baSOPIG5lIFdbp0MljtMCQyOP4jHuxWtNqV3dWzW95JG8TjBR0UCn/YWJ7on+3sLsk/uPOJLSS4tTswFEiq3rg5rAhup5BNG8DlEkZQyjjAOK9PufD8ElpItnIIpHKttZvlJH16V5PcaHr1tfyC7tprXY5dkY4yueoxwR7iuWeCq4aSVRadzohjqWJi3TevY1tDgil8Q28cqB0IbIYcdK7mLTtPSRWFlCQvYqOa4rRSF8Q2x9m/lXdK+RXk8RYythq8VSk0rGGS0adWhJzV9SpPpFjLdSTG1iAf+ELwKSPT7a0Znt4Ejd1KEr3B61dLDbTM818r/amM/wCfsvvZ7v1PD/yL7ijaaBpaMXktFbHIyTVHxTaaRF4fBt9PjtriSUKDj5sDrW7LKkUDSSMFRRkk1yF7eJrc26QOkMZITHp619Lk2aYlz9piZN01u99eiPIzLD0I03TpRXO9jnhb+XIcggggkV3/AIb/AOQPdkdDNH/I1yOoXNu9/c/ZHEsLlQHx6Yrr/C4J0W89PPj/AJGvtsc1NwlHY+WwV4zcZHnniW6lttXhSJ2QS3EqOFONy8cH2rW1OKSbTbVIzhvMyM/Q1S1ZFm15dwzsa4bn1AFdNpCiaa0DKGGZDgj/AKZNXzeYP/aUfZ5V/usmS+CItR0vTb8zTK87LAV2rnII4GPWu30jUNVTULZrr5INzF1YAEgDPSsDRIrqeS8W3ZYnENoc4zgbO1dBpWkFL/zbm4eaQIw57ZHWu2hyqF5M4MQ5OTjFHQXuuQ6v4W1h4o3RYrV+W7/Ka8T1nwf4p1e+ivdIMK2bwRhC7c5C88V7TqWnQWPg7VYraPaGt33MTkn5azPDSbfDVkP+mYrmeLp1pNUlou5vSw04Uueo9fI8fi+G/j6YcXlsv4//AFqTV/CvjfwvpDate6sq20LqrCHluTgHkdM4/Ovd4CfMI3HAGcetZHiazGr+F9TsZT/x8ROgz2b+E/nisKuIjCSjJDUG1oeSeCPGl9feNtOs9Uu2ltZWZArYAL7Ttzgc89q9xJG0AY2+navkVJbiwvlcborm2kz7q6n/ABFfTnhrW08Q+HrTUUP+vQFl/ut0Yfgc1hj6MaVpU1ZMKE3LSTNeWMEbgWX6GqEk88T4jmV/9lutaEb/ALvnqKvaasRPmXFmjx/wv614crM7ouwWC65LCrG4traHHHGTj6VuWsIUAzymdv7zAAfgK43xF4807w7qiWUVs91JlRKVcIsRb7qkkH5iPoBkZPNWbPxtpt1JbM8NxbR3G0LJKBgFuACAcjk4rSNColzcuhLnBu1zvotoXCgCvJPiT8TH+2S+HtGn2InyXVyh5Y90U9gO5/CtX4l+Oz4U0H7LaSAanegpFg8xJ/E/9B7/AErxPwnod54r8Rwadbkr5h3SzHny0H3m+vp6k17WDinD2s9kcdXSXKjvvBWk+J/FEzrp2om3s4SBLcXK+ain+6oPJb2yMd69Bl8Fazb23F5BeOvUxxmIn/gJJ/nXReHLS00rQ4tN09BFFafJt7k+p9Seua1o58kqeop/WVJ6ByNHlbW0kbFJGYOvBBGCDTfJXuzH8a7rxTpsd5ZPdwx/6RAMsV/jXuPfHWuFBzXTGSlsL1HhRjiU/jSG3R+sgz7inKoxktSgxZwTVWHcrm3iGVZo29ioqveQwRafcv8AZo1xG2G2j0rS2Wx67fxrN8R3EFtoMoRgWkIQAHPU/wD1qaREpWTOb0Sb/j5YMQRGW/75Rj/MV2PhS/DafGSwIGFHPoP/AK9cBplwsDXwY4H2Z/1Uj+taGg38lvYQAN8p5P6Vq0ecevW1xuAOciuQ8XyR3+sPFNGs6RKECMoIHGT1+taGk6j5qLk4rF1qeOXVrlgdqbsHHU4GKEOT0OD1jw9oj36nUL+SyQrhVtWJKnPcYPH8q6XQvBdtpEgubTXNQYuvylgpBB+orL1e7yTbwkwxqvmTyqP9UnovqxPANZz+NNeaZksLRbWytBsLypvIwOAeeT60pRvsa0qiXxF3xl4WSGzmv0lkuQ7M0+9QPvd+P8814JdxfZ7yWLsjFRX1TpOojXfCtpfTWuz7VEd8TD5SckHr/CcHHsa+d/F+iNpniO7slUM6P/COADz/AFpQ91nVJcy0OZ/h+tPVQE+oNNlhkhbEilT706NHcEIM5ra6tcxs9iML096s28AldRnG4YyfWmRRt5m1gaWRJEiQ4IB+6fWndBZkiSYuUx/CRjFe2fD7wHfWOh/botdi02a7UGUBA0m09BuPTg15t4X8L/2jdh7lvKijwcn+I8cflmvVFhAjVIpUIAwAGrOS59EaxjKOrRr+IY5tF8CX0LeIBchYwoTYoLAkccVuwR272kTHxGqmRFO19hA49K881HSLm7XDSyhP7q4Iqiml3cG4eZNLnn5u1Zugmg9q09j0TxB4a0TxJZx2upeJNsUZzthZV3H3rzu18D6Dqfiq80H+33tNPsl3xSMN5kPcU2eG8jiJS3kkYdB0zXOpb6zb6u121mwD5BAfnFCo2W5lUq80loehxeAfD+l6laXn/CYyTvarti8yPIUegrm9Ck07VPHmtR3Gsz2FtOQLecRlRLjrn09argXUqAssqk9Rmozbzg9Zaj2Wt2dCqdjvn8LeH2UCfxdLIoIO1uQcGqPiPVvCdsxgYRXmxgWMMQriLixkmXDGcD2NUZPDx2mQTzqV5OamVFSZ0U8RyatG2us2VuGJYwrK7OgxkbSeKia/huHBS6iI9CcVkXGkyan5flzLGIl24IJqNvC94mMXUR+qkUsRg4qbTZvgcTQqU41HozUngS5kVmuI1VQcbX70tnaXC3xvJ9blnl8vygWlI+T0PrWWnhvUe0kTfif8KlXw5qQPBiz/AL9VRcqKSg9vI6atDCYi7nJ6+Z3Qke/0ez06Not0DlwQ3Jz2rl/C0Tw/EuOOQfMt1Jn8jSaTouq2t/FMWi2owJ/edak8JMZPiTE7nJa5lJOfY16lLEVK6am72R89jcBhcI4vD9XrqdXpUjrfaiFtFnWW6fJJHGCfWpLC5X+2XdLWKMxRyMCgxuAHejTVQNeSeW8h+1S4AHAOTzUukW8jauFl3bWhcHK4xkAf1rka1OuCjyM4y+8Wav4v0CMWedNniutrNFIRuGwn610GgeGE1bQLW4vmElw25ZpGX5ywYgknv061PL8PYbDRLi20W7kiuHnWdHmOQCARjjsQa6DQ7U6H4ftre7m3vGP3knqxJJP50qlrXlsc8G1sF/DHZ6PFbxKFjjKoq+gFcTr8XnRwP7dfQhs12+syJLYRPGwZWfIIrk7yMy6cF/iHzL9aqS54aDpy5Zps8w1C9m0nxcmoQ8S206TL7kEHFfT2m6jb6tpdvf2zBoLmNZEPsRmvmjxdbrE0LhdpcnPvXZfCDx3HabfDepSiON3zaSucKCeqE9snke+fWlRful1177PbwwAq7Y6fcXp+Rdqf324FSWemLGQ8wEh/u9h/jWzFPgAA4x2x/wDWrRyMlEIPDdltHnlpz3HQVfttE0u3fdFp9srf3vLBP5mmxTE9z/n8Kto5x3rNu47WJljij+5Ei/7qgUrHNM3nvSbqaA+TPiDof2L4ga9bSDiK5MkZHo53j9DiupiulstNS5ZgogjVyfQDHNHxsVIviXNtxme1idvrgr/SpLW1h1C3jtLjPkTxhHAODtI5rrqRXsk11OKjN+3kn0scVo2pNN4nlvYolud1y8ir2cc1Y8Y3kWrzaddGwWzmimCHac7hTfBN/pfh7W4r69cw2Nu7gtt3YBBA/pV34leKNH1/U9EXSLlZoFOZGCFSDu7/AIV4qm0nG2h72LjzShLyOc8FWml6j4hurPVFiZHkyGk7DPQV3OgaFoM/jC+02awae2ifECRuVCDucivObKwsJNZl89JHj3H/AFZO4c9Riug0nTbyTUbl9G16XSxCcLLICGcHsc0SakkQoON2dDqvg2a41nWLvTydO07TDtCSkytKwUMeew5rk9c1S6ki1O3dFCIgCtjkg4rpJrDx1Z6LLeHW4L7T55P9IVFBZgSFJJxXH6/cuzX8TAAI4RcDkjNaU4RdWKRSm40J8xiafLNBKhglaJzgBlOMV13iKTUbe4Np9vlWIImVXozbc5rjYm2EEdua7OWX+19WsTcnakkHmykcYAFe5ipxpThVn8KufP0VKcJwhu7FDS9NuLpJnd7h1C/K5fA3emauQaRfLZXkSpOZJgoT5uTg54NZOp6g3iLWUtlMllo8WUhRDtLe9dDpOiWtpaS2qXN06SYYkyYYY9COlebis6UVyyjZM6qOWa8zbuc3PcyaPqMi6xC81yipJbNK2ACD3x1rf07WX1jSNeu5wQ0cCAZOeM1jePNBdLKzu7ae4uo49yOZW3FO459KXwgjyeGPESdR9nUZqXKFVKpDudFNum+WRT1K8gjW33nO7pgZrrLcwTafjyxsIAIxivPLlLhbe2mWB5Fj5yFJHXpXV6bqktx4fvJ7qH7MYyMY9xXPm1OVSUVE2wdVObn3NIX0EcTxQ8yLwFAq9pUjvpztNw+/BFcDZ+ILaIs04kLs2SRXSW+tw/2Ct0ocpJMVHrwK8qvgZU6dktWdqxEZyvc150Dk8Vk6/ABoZHAy9Qf8JDEp5WT8qb4hvBJoNm652zyEjPsKwo4erCpHmXUdSrGUHZnLpnOCc0U9dp+YdTxiivpTyrHvcvg+Vvla+nkj7q0rYri/Ffw4g06FtXiuNrKyoYwODuIH9a9dMnfdnPaue8ctu8JTZA/1sX/oYrmsbvVHKaH8JrrS5TINXZ1kwWTbwf1rsl8KxMqBooV2rglBjPvXQxqPKXB/hFL5Q3ffNS43d2XFJHJ6z4dtrfw7fsEGVgc5z7VoeHYLUeHdPcRjJt0JP4Vc16JW8Paguf8Al3f/ANBNR+GYkPhfTTgH/R06/SmooTepdEVu38BNea/E5IhrWn+WCP3D5/MV6c0YA4T64NeafE1P+J1p3GP9Hf8AmKuKsyZvQ7TR+dFsw2CPJXt7VnWBVfG+pDHW3iJ/M1saD83huxbAJMC9fpWbYoW8eah8vH2WPn8TQD6G1lT0OPrVPVVL6Rd/vePJfp9DWk0agZZap6yqDQr7aAP3D9v9k0WBnht1OlqystzISUX5MdDjpXefD++/tIX9tZsyOsK/Mxzhs1l2/wAMtT1a3jvlu4YUmjV1DDPGK6bw94WuPC1lqvlXUTXc9tuR1XhWBrkUf3vOzKMWtTpLOwvYl/0m6Ep9hjFZ/iOLadNDyDLXS4B71jaT4++zotrreUlTgzAcN74q7qXizRr+40+KKfzm+0KwZUOB+Na86lHQ0TTM/wAdXGvDVbOLTIZIlQOTMMKhyOhP+NcFqkfiiHQ9IvrjdNYyxO0IU5wm/kH6mvVvEOpWlz4avTPq8NtbShlSWNNzH/Zwe/0rg9Ispv8AhH9Euf7YMunrES8UnJjIc4RR7+9ONGdV8tJXZz1qkaXvTdkehWmsrH4ettTuSIY5I1O0cnJHQCvPfFOuyapqDlby5EBHyxAhAPy5NGt62bxYraMlYYskIOgrBuMsVb1Fd1bCfV5clTcxp4tYiHNDYtDVb65lVZLybyoY9qRhyF546d+M/nVaRCWwDg9qiDeUyt6naalZg3Ir63KVD6suVep81mPP7fUgedofvq2PrmoTfxBvuH8hVtn2/NgEdwatWuhRamrSo6QAddx616LUujORTgleSI9M1LTYpfMug3yjKqIg24++TXQ2/iI3A/0S3kgjxjzJEjiUfof0rKhg0/RXPyx3Mp6FhkCtGBhIPt+obZAvEURGFz9KnllfVmUpwfwo1ILm6YLLc3MjwMcRopIeU+w4wPetK2tXYeZM4iUnIji5P0LHkn8qyIJXjk+1XJ3XDjgdkX0HpWjBdFmDMcY6D0rjzDFxwkL/AGnsjfAYaWJnbotzdjt1mGZsFSP9WDx+J7/yp8tvbyxeSsCOuMFSPlA9Kzbe6aXByfK9ehP/ANan3utwWCopVpp5TtigjGXc+3oPc8V8VVxFfEz1d32Pr6VGlQj7qsU5PB9jHeLexOLZkBz83yfkaryahpdvlRq1pLt4JR+B9T0H51qwaJNqjrc65KJR1SyjY+Sn+9/fP149q3EihjjEaRrHGBgKo2gD6Dit62QfXkpYmVmc0M0jhny0Y6HLqyPEGRgwPIKnIIppZUQuxCqvJJ7V0jadYtGV8hIwTndEoUg+pA4rhvGdlqdjtXbusG6TJyGPo3pXz/8AqliPrChzLk7/APA7npvPqKoudve7GNrWtPfyGGElbdT/AN9H1rP/ALVu0tUtEWJY1yC235iDUQHFMcc1+hQyvC06MaCh7sfz7nxsswryqyquWrIordYI1jX7o6Zr0Pw2NmiX2eMTxfyNcCor0DQwF0XUAsiSDzYTle3B4qMdBJRa6F4GbdRnnOtTvBrYKEAs8ynI7HFdVpsiwNaM3HEv/opq5DxCCdZj29VdyfzFdXBEZI7TntIf/IT18hmP+9I+6yr/AHRnVeCruJ5L15pPKU21sSxOMfJW5H4h02HUBsZpd52koK5fwxpU13bXUEK72NvaHrjA2V1Om+D0hzNduS0ZB2p0616eGjS9nzTZ5GJqVva8tNfMdfatd3miamxDLB5Eg246DBxmneH3H/CO2X/XJf5VZlR4vC+uQNH8qwyNuP0OKztHdY/DlptPJiUD8q4MQ4wqe6raHpYZS+rPmd3c1LecjUoTn5WLLj14pLsDKRHuS5rOa4FvPBKTgK2T9O9OW8+0XCyH+KMfrXztWpzSOqMbK54v8V/Dv9ma+upQJiC++9joJB1/Mc/nW38HtZa0mk0W6kKpct5kA9Gx8w/Ec/hXbeMtGTXtBms9o8wfPEx7OOQa8Rtrqew1SK4QtFPDICPVHU/4ivaoyWKw7pPdHFJezqcx9QBbTTWM+pXCxWw4Vj/G390Ack+wqG88daHBATFFdyYHyBLZgGPGME9OSP8AIryXxH8RkaGPWJij3oTbBbqfliJHbPX3Pf8ASsEDWUEOpza/dNfTgFoXx5QYjO0r/dx3HSuWGXK37xmksR/KdhDBf67rTwQxTNfalLJO4t5gnkjGSwc8YX5V966LS/DDaAk2p+KYEmsrBDcedNcu0m5eV+RXKHnHUDnFY3gzTtR1a3TVIZpbWO5LW8zW0u2SzKMdysDyc54K+oyOM1mfGfxmbi6i8NWkzGODEl2QfvPjKoT7dT7kelXKU6lRUKe3XyIjFRj7Se5xPiPxHd+KvElzqlzndM2EjHIRB91R/nqTX0J8NPBw8MeG/wDSIwNTuQJ5m7qCPlQew7+5NeSfBjwtBrviCe/v4hJaWK/IG6NKfu/kMn64r6HFxtW0lzwylGpY6sopUIbIuhBv331IEuvsfii3HSK+j2/8CFbDuyzSEDqvBPTNcr4hn8hdNuARmG7UA+xqwnjC2aKNZVCu8jwybjjBXuP0ryo1ox0bOp03LVI6eIfutpO7jk+ted61pZ0/VpI1JEL/ADx/7p7fgeK7yzuUmgjePO1lBGRg81jeKrRpdPadBl7Y7vqh6/416uHqpNLucsonH+QDj94QfrTltE6kh/rTY50bG4VZXymXINemZkZsrZz80a1zXjDyLb7JbwqF3BnOO/Yf1rqTFG68qDWJ4h8NtqsUUtoyJNCCNjHhx9exoTsZ1E3GyOIQgtOP76Mo/Af/AFqs6RKW0mPPVGKmqjRSWl4IJ42ikQ7WVuoJ6/zp2jSYt7iI9UfNaHC10Ox0O8kDE4YhAW4GagllkZ9zgs7klUHLEms6y1F7OQFWIRuHC9SO9a9/4m0u1KpodlJJdvhfOm/hJ9BRclpiQ6O4gk89ArMQ5Zhkb+2PUL/P6Vg+O1i0fwZJDbDbJIRDH67m5JPqcZNdDdX8ttYS3t1KZREvVv8Alo/YfSuV8awzzaRobytv2KZZ/wDfkzg/+OkfjXRQSlNJmcnZXOO0jxD4nsUgij1efyIECxwsAyBRxjBFXdOlbU9dlbU0jmubo7hMyjJIH3fpgcfSongCAOv8Pp6UyRZYyJbd9k0Z3Rtjow6V6lTDQ5WkjKNefVlvWvAcWpyq0Tm2cDsMqfw7Vjp4PudJbbcREr2kXlT+PavTbS4hays3GTHPGCrdSTjkfWrYiZl3Iwx0yOQfavDqQ5lY76OIcHdq55Q3h+IyBwBmrUfhqCfyhKCVjOQo6V6SdIsEtXuNQ01mDcI1vJ5R+uMEH8qis9H0i4lC29/PEf7txB/VSf5VxuE4nqQxNCe+hyV/qNn4dtrdbndGk+drKuRkdj+dVV1rT75T5FzE5+uDXsGpfDrR9d8MrY6g4KuQySwL86N6jP4jmuQ8W/s6W7aUs3hS5n+2Rj5re6kB80f7LYGD7Hj6V00buOqLljVTlaFmjl4rtkAMc7r/ALrVv6JfyvDKZZWkIOAW5xXlF/4P8VaJk3Njd24BIzkkZHXkcVTh1fxBp2RDcXaDuCpIqMZQqVaThB2Y/r1Oe8T3S3uXjkfc0coY5AZMYHpUplidsm2jP0JFeJx+PfEdvw8qP/vxCrkfxP1ZCPMt7d/wIrwZYHMFtO/zKVfDveJ7DmwLAvY5HfbIRSqdJ6PZT/VZB/hXlUfxUlwPN01T/uyGrMfxTtCf3mnTL64cGl7LM4ef3D58Kz1Iv4eVPnsb+Q/7LIMVk67L4SSKOKca1Csuflj2EfjXIx/E3RmHzQ3S/wDAQf61n6z410vVJIPJ84CMHO5Mda78t+tzxEY4lWj1Zx46VONByo6yOqsl8CWk6Sw32uxspzholYV0UeueEuM65dAf7Vmox+leRDXtP7z7fqppTrFi33blDX10sHhp7y/E+bhjMVDRQ/A92sfEHgYIfP1C2m95Ith/QVoLqXw+ljMgv9PQDjBk2n8jXzw2pWZxm6i/76qVdVsvsjR+dCSTkHcOK53luHe0zoWZYlbw/A+joj4Jdd6X9jjrkXArw/ww0U3xIjeJgYzPMykdCPmxXNPdWzqVW4j5GPvCtf4exEeLbBSfmUSZ/wC+TV08LTw6lyO90J4mpiJR51azPUU0P7Ksgt5+HdpMMMck56iprKO7Wb/SFGFU4YNnJqC68SaVY6sNNur2OC6KBwsnAIPTnpWjFPFMm6KRZFPdGyK4ranp8zsPNU9UAaxI3BfmHJq3Va6ngB8mZCwPPAzUVaaqQcJdQjKzTKF6AmiWvzA85yKwJgGtVGcArXRaqEOnQCMYQdB7YrkNSvEtdPBZyMJ/D1/AetVCKhFRXQTd3c4DxreLNeJbgcxljn0HAA/Qn6muTyRzWjfO9/qchwEyemeEUev0rPYZJA6E0kUzvfC/xm8V+G4EtftCajaRjCxXYLFR6BuuPzrtrf8AaVnRB53hyNm/2LkgfyrxEWr7SWBBxkVHs4x3paMeqPd2/aeu1/1XhqH/AIFck/0pF/ak1VW/5FuyK+nnP/hXhGz0oCndjvTshcx9Haf+1NEzAXvhdh6mC5z+hFdNF+0b4WezE8mm6ojEA7QiN1467q+TgNrAiuz0TSo73TPOG792G85QMgA9D7fyqJaFxXMdD4r8TSeMvFt5rbx+SsgEcUWc7EXgDPc9z9a622l+zWSSFgNkYOT24rg7SKFYQmck5UjuD2NdfqbGPQLk9NsFds5p0opHBSpyjXnJ9bHLaBaG5glXCvthllIYZBwpNX/iPpunwePFOn20dtAUhGyJcLuKZJ471zDXN2mmRx2ePMuCY+fQjn9KeLuU2tgj/NJITOzsSScAgV4rVotn0WI1cbdEbPw7fR7TxZcXGsag1pbgMquDj5sjqewr0nwjr1pb+N9d06EWV5p8jpIJ5ZVBOV7Z4IrwlZVLP0w554qLfbx5M9zKgAwgjXO72NL2bqKydjBz5VdnovizxH9o+Id7FpciW1rEy25W3wFlGRuzjg81ymssJzqTIjlxdBTxwBzWfoV9aNrNpBDE4LyruZzknmtXX78x/bIYpGQ/at4CDAI55P41VGDp4iMTOtNSoSMq1029uh+5s55f92Mmuzu7FLXT4I2+WeSBY3z/AAADJrC0nxHrc1xb2i6lOsXTYDgY6mo/EniC6mCwnG6Rcs3fHpXfjfa4icaG3U8/CRhCEqpj3HkX14sYYxhOEbOBj1rutAlzEQz7gqhd2c5rzRstXbeEoZ5tJ2RKWbnH51wZxhFCmpReh6GExTqPlktTpbgr5ToSCjjBU9DWXpGmf2bofiEJ/qpI1KfT0qpfT3lrOEliljXPV1IBrRspzJ4e1UnpsX+deZgFOlUSezNMSlKLZm6B4gWzsm0zaDuJbkDnNZ1/Io8MaqWSQf6QqkD09van6bpcb6l9rZ2LYwB2FdhbeE5b8fYo/LBu4xcLk8EDiuuvUi8W7d0Y4eDVFX7HjQNpn78qf7yZromuIovB9qUcBDcN8xX2r0R/hdqC8fZYX+jiqV54MvDAdNWxMsls3mOigHbuHFehVnzuN31MqcXG7PMXvN33biM/XIroNYf/AIpXRQSCcucitafwbNanM2mSoPeI1S13yYdK0+Nk4VpAvbHSs6z96Hr+hcNpXOes0DMdx4optu4iPdqK2M0fUMkoUDLqAP8AarmvHU4fwrKEkViJYiQD/tisMeIXbkW8GfXGazfEGtzXGktEyRIGkT7nXrU8jLc0eqpc/uY+cHA/lTjc/wC1zXls2vapcgbrkBQMDAxVaS9nYhmuJnP+8aPZsftLHqOrTMdDveMgwPz+BqDQZ5o/C+mggIPs6YPrxXBw6tdNpk8X2wRoUOQ55PFdBoZsxotqs+r/ADeUPk39OOlS4tApXZ0jagu7lyT04rg/iJMJ9W04rz+5kHI9xXSgaVbkCO7QH3krk/GbRPrenLFIrjynzg57iiO4S2O20C5z4dsRk/6lePwqpb30kXjK8RSwja2QlfUgmo9Gv7GLRLMPcorLEARu71StdTtP+Exu5PNXYbdVDH1BNIbOml1EgHII+pqrqd6ZdCvcH/li/wDKlFzZSqSZFPtmqeoTQ/2dcoNp3RMOTjHFAyzoOqzN4f06GIKW8pdxdsBVx+tbSskhkZpEysRJGOi5HWvDZ7i4/tQo8zrFHDGsYDEDG2up8M6jdR+F/EskchllhtVEYc5xlulc8pp1eW2xHtLKx2N5oGl64I7hXU7M7doGw/Ud64vxbo3iCxgia3SyltYW83bbrsII6AjvV/wxrVndWq2V3MumzxNlow2N/wCPpV7xhfaPZ+HpVmuFUydNjZdv61Sd1dD0auY+jS6hB4dP9u6J58Vw7TFnYKsQPQDvWLf3zz+XbxokMUY+WNBhVq/rPiC11U2i6ZPI1ksKgq2QN468e1YIJlvGOcZNfbZLhVSo+1a1l+R8hm2IdWryLaP5kc7BJEA6ZwSe5pJsmEn+7zVW7l+03JEfCQ8j3IrpNH0X+0I4p52227joPvMK8/OYpVFU7nflb/d8j6GPDp9xfxtFBGzsRkYHftVjTtLluYZCZFUocMDnIrptHt2sVkt2Pz28hQ44z6H8Rg1BeqdM1qeRULQ3gEiAd27j8+fxqcoxkaTlCe24Znhp1IxlT32Obvv7P0dgNQvOXGVjjUsx9yOwqG31CK8ikk024DLEMyIQVZR0yR6e9c1c217ea0zanm1lmO4mVTwOwA/Suv8AAGnadaeMbYmYzJJHJG4dQEcFTxiuz69irury2gvvOZ4OhZQcryf3BY2yTS+dKW2ryc1alu/Pm84jbDF91a0fFmjf8I/cBLfd9iuMtE2c49V/D+VZNhH56ZY/uwenrXrSxtKND6xfQ8r6pVnWdJrX9DWtWknbzpTktyF9BV2NvPYD/lmDz/tf/Wqi3zARR4P95s9B/jRfanDo+n+a4yfuog6sewFfDV6tTFVXOW7Pr8PRhhqahHZF3Vtb/s2KOOJTNdTHbDEvVj/QU/w2TaX7Sajia+uOHmzwo7IvoP51gaZZ3G59TvWDXknGM8Rr/dH9at6zIY7SK6hcq8bAkivqsuy2OHh7Sp8T/A+bx+YutU9lTei/E9AeVohuB4pq3TsrEnpxVLTL1NT0GOcYJZfm+tPiAigUEkd816KSOJttmotyltaeZIwHtnk0kezU7Z4p8+XMrJ5QPA4/U/pXP/ajdsbmY5iRisCEcMe7f4VrWcpiaAdCo3H8amVPS44VPeseY6np0uk6jLZzMGaM8OOjqeQfxFUj1r0HxvpS3NvJdRjE1p83A+9Ex/oT+prgAuTzUp30JmuVjOQ3416H4cUHw9qJ9JYv615+Rg/jXoHhxh/wj+oDPWSP+tcGP0gjtwGta/kzzvXY/wDidTn+7u/mtdbpMYdISR92OX/0U1c5qcH2i81WYf8ALBQ35uorp9GQmBT6JJ/6Kavisx/3pH32V/7mzqfA8oS9uguB/olpnn/pnXZXd3BbaZMzygbgRzxXFeC90V3cbV3MbSzXPp8nWty/0JJJ5Lu7lxEF43NwKarWXLFXZlKHvXZe1KYXHgzUdinDWzkseM/LXOacjRaFYxMMFYlJB9cV00epWdxYGzhPmhoxnA42kHv+FY8w4J/KvOxFW70lc6Ka5afJaxj6xv8AsrNGwDx/MuTwadZTb0tpCMbwnH4U69IYHjIIwR7Vn2cm3yEz9zI/LP8AhXkvSZuvhI9a194Yplik2SyZVGH/ACzQfeb68gD3Oe1eT6zpVzZ3JnntWt4bv5otzFiWAGc555znmu91iW1tdWsWvG2QkK7kjhgrsSPzK5rM8XazZ6zYfYIo5VuRKJGY4zFg9O/JHavfwd4KKir33POrWbd3secQF9b8Q6fpstzDbRiQRCaXhUy2SWPcZr1ay0OL/hNU0ttUjuIrKYyebKVG4R7cqOedzHoegGa4RdIsLQFvsyzSnvJ83NU9VeaKx3RuY/mGQh28/wCFelVpSneztoc0Zpbo7/TfH48A+LfGOnSrJciWUy2qM24ed2LE9sHn6V53ELzX9bYSvuubuXc0rdMscsxrT0trbWYW86GOSYDksoJNV30iCQAoMBWIMb5I/PrgdcVMKMaScluxubnZPY9q8CzaZ4etL7T0vbaJFt1k+aVQdynknnvmuz0bWIr7w2LqOZJlt7rBZG3Aq3HX614J4I8NSz+Jo4pblILcqBubAbcy5AA7n8RXsPgm1jt4dS0QOzB4G2FzkllJYV8/iacIy+K7Z3U5NrbYd4l1MlEts5KXG4H2FZd4n2vUxAq7hPdOMeozk/zpmrOZ7hXbrjBqC3uZDrlwqrnyJHiT3OeT/L8q8qceZnoQdlc9U0a4LqM8LnCgdh0A/KteYKZAHAKOu1ge4rmfD858pdxBfGOOi+1dNKN0atmvQpN8vocdRannF/ZLpmqzWrDAjb5fdTyD+VRGRMcYzXV+K9HW8t4tQQfPCNj4/u54P4H+dcp9gQ8En869+nNTimcj0ZIsgHepkmT2P41FHp8YGP60/wDs9Af/AK9aXCxheNdMW90sX0KgXFtycdWT/wCt1/OuK05Nuo3I7SJuH869ZjskkyrANxgj1Fec6npbaP4la352AYQnup6focfhVJnLWhrcg6jikiaOG6jYfPtPGP1NQSO2dinH940+GPGW7npTOexc17Um1V4IFURW6EBYx/M+9aviayNxYrCi5W605DGf9uMkj+WPxrIS3BnQt0UZNdkoj1L4c/alx9p0wtg98Zzj9a0hJxaZk1c8kjAeNT/CwqJAQNp6rwakt2O6WNhgo5wPY8iklwlzjpvGfxH+RX0MZc0Uzjas7HR+GEF/pV1pUmSYmMsJ9M8/41Pb6ndWFygnVpFBx5iHD49PRvxqj4QufI8S2wJ+VzsPvWvqMdv9vuLZso6udvHBrxMTFwqOx0wd1qbb+MbOe3EF1BHIo4wV8lse2cr+orR0N9Gmk8wWkpwc/wCrLY/FSa8y1DxVb6ZfHS7q/WNoztdDEZFjPoSAcH2GcVr2+lzzpBcRSx3P2r/j2jtDnzvfI6D1rncZLVo10Pa2vLKBIyTsDcIrDBJ9AOp/DNVb7XZorUmJZITINqsygA+uM85x+WRWV4U8LpoMDT3Momv2X95KTlYl7qnp7nvWdqmrf2hftIOIY/3cS9MKO/49a3w1J1Ja7BOXLEsCaPy2DDK96zJfC2k3Tb5LdFZuWKDbz+FOhnEr7s/Khx9TWpplu2o6lFaoTtb5pCP4UHU/0/GvVqKKV5IwjKV9Dmrj4ZwXEZmW2vPs5G5XBVgR9Oo/Gstvhjoc3LBj7lV/wr3xTGqqoAAA2qPT0rC8ReGor8Ce1UJcnrjgP9f8a8Gd224nqU5LaR4tL8JPDzDJjbP+ywFUn+DugMpIN0D7SCvRGsXhkZWDB1OGUnoaaIWHJiJP+yax5pdzp5Y9jzlfg7oysSsl1yMcupqldfByFzi1vZoyOhkVSPxxXqgKqQGifPrtzUgliQYzn/gNCqSQnTi+h4lN8FdYYkpfWz+nBqs3wY8QrwJ7THuxH9K95Qo65jHHfFOZQPvL+dP2sheyifPknwi8SqcKbN/+2mP6VCfhJ4pJO2C2fHpMK+g9kbHG3PPUU/7Km75cij20h+xifO9v8LPFf2hd1lGoVgeZRzzXQ+DI2j+IEEZGGQzAj8DXtyw9AwBxXi3hDJ+JRJ/vXB/nXdhZuUZX7HDioKMoW7lnxRZLdfEC4nlAKx28cYz+J/rUlrpIWKSa2ne2MS7soxGfypfGthqo8QzXlvDIbZ1UBgu4cDnp0rn49WvIAfMhLDodh/pWbLOlh17XbMDbdi4UfwzKG/Uc13jW8VxHG80alyoPHY4rym01qG5nSI5VmYLg+5r0vxB4W1jVY7BrMRwrG+4mWd4uMeigsf0q4p9CoxcnZEetrttIlXhQcVxmr6ZDfWSCR5VJUcIxAP5V1Gote2DR2+rRLHniN0bfGx+vUH61nzHHKcj0ruhhudXbG6covU42P4Ym8QzJc/Z4W/hHzE+3/wCutC2+HNhanfIjTt2LnP6V0FpdyWku9DuQ/eQ9D/8AXroUit723EsR+VvTsfQioqYdUz08NClJarU811bwmknEMSwj1XP8q4LU9CvNPkZ3UmMH72K99mtSDsbGT07A1z2p6ZDPujkXYSMEEVyuK3RtVw0ZrQ8NL/Nmp4mUnmu5fwIPPYIUeNjnJOCKqD4eXBu8GYeV7HkVJ57wlRHJxQTSzII4Xk3ElQoJJx1r0bSPD13eaQl7pN7aTMfvWwlCTKf7pU4zV/w54TfS9St5VZnEbblXGMMeM5r3/RLKK3DOIoYpIG+cKgwwIBzmocb7nXDDKEbyPnK30LUo5UvdRjmt4G+6WiKhsf7XSt/V5gPDd6xJ/wCPc8n6V7hZLDdaZtnhR4pwWeN1BUgnPIP1rD174daPq+k3FraxtYyzRFFaJjtBI4ypzx9MV2OmlCyPNlSkqjd9D51hnaDS7S4jQMySDrzwQQf51HqGi6vo97bS6jD5dubUmFlYMpGPUd/aug1/wfr3g3TBDq9i9uo4WdP3kTfRhx+eDXMPdm408wNdNJ5ULbUIO0A9/rXkqL2Z14maumuyMWwM95dJBHjzJWCKCe5roNf8IXmhWcSXzo7tIV3RnIU4Bxn6GsLRruPS9Vtb11WRbeVZCp53AHpXeePPFOj6tokslkkoluLhJE+UqqgKAcjpmrktdDnjLTU5HRdNMOsWlx5mdsg4xW7JbMviK9s5AGiuv3sRP8LVn6Jd2cd+Y7xJncgeR5YG0P6sfQVsapdJc30Uju4kityy7RwBuqacZe1vPsTVkvZe73K+iafjxDHAuMyZiGOcE8U3xdYQwPKf44JvJBH8QHH86ltlbTr6LUYBvt3+ZgD91+zCkuJ7e9iuI53PmBGKhv4mPOfrW86zVaE+xy0n+7dPuc9pGnS6nqcdtDGZCcswXrtHJru41Og+EraaOIrdXM2Y43XnbnA4rmfDdxPo+pQ3FtIVunIUY5xmu0vtQgbW/t+tt9qihkjhRA2DknLMMdMVGYy9q0/so1wsbaLck+KurSRR6TZyqFTyvNJxzu6Vj6LKJPB2qvkEbBjH1FVfi1q1lf6hZR2krSiCJgwJyVyeAfwqPw0Svw21R8dR/wCzCuenBc0Z+Z0VZNRkg0x+R6YFen+HXP8AwkOnLkHbpwz7cmvLLVGgtoJTnbIgau/0/VLe514XWnXMcRW2VNzDClwvQ1x1ov6zJ+ZtQkvYx9D0lnA6DmsDSpM+MNbJJGFhH/jppPD/AIkj1S0dLqWKC8iba6E4B9xUOky7fFGtv5sZDNEByOflrra1Q4u8WzpDPGoZpGG1Rkk9gOtfOXjq9ivJ7aeBQsc8k0iAdMFq9L+JnjC40awfT7RB5txavI0gUEquQPw6mvJfEAxpGikjnyCf1qpL34f10M7+7JGOkZWbCnk0UxGxMCe1FdZzHqP2K3eDMF3LK3p5WB+eaytXgaGzy4H315z71LDKhPGmlv8AgRqPU4zcWaxRWJjcuuMZJJzT1HoWoXZ8INpz3JxV5bGURlmuLcDHC+aKxzp2oJIY3tLgOD93Ya0IdF1R0G3T3GeNzxsB+ZFDEtStPC/kyhWX7pHyndmp7ayjZF/0gjAHCxEmtC68M61a2xNwqICvCxoWJ/Kql1b6nZuYWt50ZFGR5belLcbVjSg03R5EDXGrkHuvl81lazBYQazYLYzNLlH3MfwxVRobwjLQSqD1JQioEXZrVsrDDBSSKGrBzXOs0y+0iKxgSewEkqjDNnqatw6ho9rrdxcPZqsQiVQnB555rhw0kkpRFcPuI2gYNXrHSdSne4hW2kDqVOCemRUNIakz0GDXNJnkCxWmSfbGKl1HUbRLG4X+z5CGiYAhMjp61zekeHNQgu1eQbQP4iu6tm7sdXeyuFF0QhjYbdmM8VLtfQ1V2tTz3xtqxhttGh8tAILVTwB8ze9dR4csNOT4ea3dW92sst9aK80ecCIg9M1z/jjwzO/hy1vAioIIgzuepGBgVseHNBk0zwBqEU1xGxu7VCQhyyZYcGpcYt3I5TlrW1s7dZp7q4e3iuMxIyHzNvHf61jSbtTsoEEUkvlMYBJjlueM16RF4XsoLhUvPM+zSr8sinBRhWbrXh2x0Axz2115/mg+Xhhyf4mIHoOn1q8PRVWpGnHqYV5qjBzfQwreOO18mCL/AFcQ2j39/wATk0+7kFtBI4Pznis+S6EZwD8wAao55jLGuT99i1foEJKEOSPQ+OdNznzyJ7eLbasxPJHNdV4Lut9hNbu2Wgb5R7HpXLzSCGzjH8T8/hVvwrffZ/E8cOcLcIUI9T1FeVm1JVKGm6PQy+o41bvZnd3qEahDcp/y8x7Gz/eXp+YP6VwviPxA82s28aSYhtHwuO5zya7LWJZG02aC2SdrpMSRqIiBuB7MeM8nivMpvDOtTanDaPAEuJiMKWB257tjOK+QpuzTPonqrFvVoJNR1feeq5DMOnWojetpd/bzQHBhbNdjH4RuoYlgk1C0+1OnJ+bBP5VyWo+G9T+23FrCguZYmwfLB5/MV9VXxlCdFqMtWjwaOHqxqLmWi2PQbnX7bxL4FmUsPMieNxnqp3AH9CaxkxFEqoo3Ywq1zujabrumSyLdaZdR28i4ZthK8EHqPpXSWjRSo0xEke0ZIkXbgV8vzy5FTvoj3OSPNz21HmaDT7Z57hwqL8zMe5rE08trmovqlwCsSfLbRnsP731rC8Q63/bt+La1JFpEf++z6/SuqslWLTE2jGFA4r6TJ8GnL2s+h4ecYpwp+zh1NS3I+yyxH61VvQX0uWJgDxkGkiuhEiytkqDtb2pl7OI7eQD7hGVNfUNqzPlIp8yNjwRdqPDVyGbHlvj86vXuoFrjyFJ8tlALZ6Vy3hW5I0TU4hwWAYfnSx6m1uzvKd4PHNZU7Wuzrr83NyxOotz52+bI8qJfLiUdBWnaTBiXHUmuYtNbj1HSgYU8smXYADnIHetuzkG0KucDjPrVOzVzON4zszW1CZP9Gkdd8bqYpV9VPBFeaanYtpmqz2jEkRt8rf3l6g/livQr759LUjqrVz2v6c2o2lrqEQ+dQIJfw+6f5j8BXLJWipHU/ek4/M5N/u47132gps8P35x/HH/I1wN5E1rOI87jkZx2rvPDM32nQr5SeTKnT6V5WOmpR0O/L1apZ+ZyUi/ufEhPaGM/+RVrf0OQixkb0jfH/fp65jWtSa0vrm0iaMJeoVkyOSFcEYrasrkW1kOcB1Yf+OMP618ZjnfEI+9y5WwrR03hTUJLfV9QSPG8abbuuenyoP8AGo9a1K8v7S7M8xkxIAiDgABwKzdHkb+1NSdOMWMcefcKopDMGsZGLZJy2f8AtrXPUm1deR10qSk02js9FliGk2asfLd4Y1U9AeDgfoatXSHaVIG716fnWZZq0+haYkSb2xC2APTdzVPXPEf9jzW0EsRmEu4sQfmUA4/GvJoUJTpqUOn+ZVZJa92SXHAKk7WHZuM1j2TeY0xHJR2/UVPNrVhdw/u7lM/3JOCPwNZOlXsf2+7t/MQs6h1APvg/zFTySctUY3sil4616PR9GFuI4pLm6BWPzFDCMDq+D3Hb3NcfoUUiW7TPbOyZ+9I4QN+J5/SqHinV21nxBd3iENFb5htwRkYXgt+Jyar6ZJ9r0xmnAmlUkbn5P619ThKHsqaXVnk1p887nQTXJDs32Nx6eW6v/PFc7rlwZLd2WGTHGd8ZXafXOatW9oqQKfnRs7zsYr9BxVTV45nsLhvOZjGUVhgcg/hmuwxF8LtK96PJt5Gxy21hnH0NdNfQopeWPoSGI6EHoeO1cNpdsJpXYkgLGSCDjB7Vu6Tq89zAYbyQyvH+7Eh+9tPY+vsf8aQHongg2dywmkj8y7iYEO/OMjgj0PGPwrtNIvBY+M4ZWOFdgG/Hg/zryTwlqT2GsWxJ+SU+S4984B/P+dekXxMeoxyA88HNfNZhTdOrfoz0cO+aNjR1+1+x6nNB/wA83IH0rG0+QsZ2ZuXmYlj9Tmux8UQpd29pqSdLmIbj/tgYNec+HL1ZrJ7lzGFeaRlLnjG8j+lec6b1kjsjK6sepeHBGQHW4zEnqeSffsK7dW3Q54wBnca8f03xdZ6a/wAqm+fPyqg4B+vQVsWvibVNa1Ka3vAkFs0IeKGI8DDYOT3PIrqw1KUnZ6JmdSLtzHU6nr6QwS2tqiTtICrsfugH+ZrlRayOwbcMirmwAcA0+McYPB9a9ynTVOPKjheruQpbsE+Zh+dTKip1NNlVyMLgg9aiUy7sYIx3zxVjLauA3GK5jxxa7obfUl5MX7t/p1X9c10aLIw+bFZ/iOJpPDN8uwnbHu+mDmmtCJq8Wedum1znknnNEZww70wSF4YZP7yj/CnjrVnCzSEqi3bI+c+vpVrwjrcVneT2F6SbG8UxyD0z3rK81SgHANUb2J4WEyA468U2QtC9rvh1ND8VRJKVltb+MmKVDwcHj8arXnhuPyhMJ3IjYE4XkAnB/n+lZ+sa+bmxtgxJktG3oSfzFdfA8F9ZqxHyXCYJB7EV7OCqc0OV9Dkqxs7nPRWUWkX0czuxMbB1Y8AgGtrXNTsrC8e9iIknbLxMw4XjIOPWsbVb2G20uOW4TLQuUKMOrrx/TNcJeapd6vqXUksCAM+1bVow+N7omF9id/CdveKZlvLgzyncSwDbmPJr0r4U6XrHhSV49QjWTT7+MvaTKQSrg4ZMdVJGDjviuasL5dK0hIIFD3pHz3HXaP7q/wCNas/j1PK0fTkJUWgLNIepc4/SvIg5VJcr2Z1t2Vz0LxBr4+yfZLZyDIcuR/d9Pxrl5LhjtUDLOcCo7t/OuWulf5Jv3o54Gf8A6+adaIZG85gMHhc+nrXr4eiqULdTlqS5nc0Y18uAYlyUHeu18I2z2OnPcz/8fN0d+P7ifwr/AF/GuT0S2j1DWkgcfuoQJJV7Nzwv4n9Aa7n7k5bONx4B7GuHG1rvkR0UY/aZqG42y25J6virrSBZyuei5/Wudluf9MtYu/mdPStaVsasq54MZrzkzouZniq2RRFcpGMltjkfp/KuaRh5nTBrsdQge50y6QgHcu9ABzkcj+VedJrdq2WCzHP/AEzNZzWp2UpXVjXL/wCz7UJGijfz+eaxZPE2nwZErSp9YzzVc+MtI3DN2VH/AFzPNRys15kdBszl4wysPXoaRpJFz5gCD1zxWOvjLQyQP7RAz6oRinjxPobllOohwOSAtLlZXMu5sAsV7GnKpY4yB7Yrnn8VaPndBesR3Xyzx9Klt/FNjcn9zJLIR3KbaLMV0b+zaMuMAd68R8Iuo+JUo9PtH869aOqpImUuvLOM9Af0ryDwiwf4jztnPyTHP4iu7CfDI4cV8UD1VmBIrOvtD03Uc+faxlv76jaw/EVcVsipbZQ04J+6vzGtbXCKbdkQaB4Q0Xw1eDUrmH7ZLjfH567hbj1A7n3PSu5MltqkAlsbqMSMOY5Dgk+1cvqV00Itp8bkHysD3HcUzSnFnro08Mot7r97au38LdQuau3Lse1TpKMdC1dWkOpWN9bXsYYxLux+ODXnl0r6RqH2WUs9q5/cynt/smvRr9ZI9bvI2+TzoC359f1rCv8ATorvTXilUMMd61pzcHdFypKcTlZkIO9efUDv71Y0y/axuMnJhf76j+dU7LzIdR/s2ZvmJxE7cbh6fWruoac+mzAPgo3XH8Jr0bxqxPO96nL0OjKpcr5e4EMNyN61QZEaXyLpQG/hb1qvpl4yKLdjyDmM+h9K09QjW6tFnQcj07GvMqU3B2PXpTVSNyjJo0YbKgg+o6GkWyMXdTj1qWyunjtZJrieOC3iIDSSthQT0HqSfQc1HPrujSTm0S/Vbr+5LG0e76bgKzsXdXs2bvhjT4r3U8Tx5jjQscevausvL9be2itYSN9wCn0Hc/lWJ4Xhe0spHcgPIMkHjj0qfckji4C4O3apznj1/GiEeeRFZqCdzTjn+VUXgdK0reUyXMS+pyfoKwLduS4+grStpJ4YzdrD5qLxjv7kV1VHyq55kYc7sdLdfZru0kt7uKOa3lGySORQysD2INeB/ED4TWvhrUU1TTC76VcAwG3Y5+zsckc91OMDPTpXuVlcW+qae8kDh0dTkZ5BqpcW0et+GLjTrkhhKpiLH+E9m/A4P4V50ldDnS0fkfI2l6Smk+IrW8ngWawLmOaKQA5UjB4NdTq9rodjf2kcTi4sfMDmM/MdhxisPXZ5dJ1i60+7jKXFvI0cgYdGB6D2qpYzPPM0qjzEjxheuK8ys5N37HGrLQ6C/wBEsr+91C+0p4kt7VBMqE4LeoArmNaubjSdTiDRhme1CkHnGSTVlbkJftHDIyhx8yt0NJrdst9LDIJQsyRqu09D+Nb0Jc01z7BNqMHYq6fq05gmjjj/AHKLuKt0X2qkdQQTGSRw0rnJGOBWwloLLw8XmULLcSYx/sis25sI7bTzcyL887AJ7KO9dXs4Tbael7HFzWdmjR0q5U3iLuUux+8BitXWLORbGCN5Y3lluQxCtnArjoL6KCUMHHHFbXh/UP7X1u1txHtVZAfqBUYqlGmvcNcPUlfUp6jeaedVuA0TlhIQT24rqIZ4IvhtqLxfKjBQPqWrFu/CK3NxJNBfrl2LYZfU1pSaNND8PrzT/NRpTPH8wzjqTWap2aZ0ynCUWkwuNbs7LRdKiuI3LPBuDKM8Zq5p2q2c+kvcxw+VEz7ACMHPrWK2lS3FlZ20wBkt4tgIOc81ZksvsPh0QtMqsJiRxnJx0rorwjTlCuurOKhOUoyotbItLNY2UiSySNuuJBlmcnaPWodbljjtQbS6eZPMbZKhIDAd6wyfMiR7wMB0XHSrWpTLDoVj5X3TurhxFTnmrI66V4waZz2sX1xPPH500jnbjLMScVt+JGxYaKAR/wAe2cfjXLXhMspctuPc+ldP4ije4t9DjjHP2Uc+nNXPSUPn+RVN+5K5jqgZkLEABstnpiirG77FdLGxDjGSHHBoroWuqMrnQQacrMXEs6N7SmrsGl+cwH2q6wvPyyMTV8fEcysDJpGnjHfyqvx/Ey1Qj9xBB6lLbn+dJyfY0UV3KFvp98kvmRXWqKQfvb2zXQNB4h1O0W0k1DVzCCDiSfaM/lmq4+KlgiBTPcEeiwKP50rfFHTJcKZbok+iKDWTbfQ0SiuppQeDr+HZKdcvY2HI23BbH51YvNKv5STP4i1Nm6Z80D+lchqvj1ZYwbOa6Dg9JCCP0rMj8d3okC5hbcedwzii0mNuKOz/AOEbmncCTX9QZRyF80Gua8WWN7od/bXTXstzvRvLaUDK7e3H1q9a+NjAQyagiOfvKLYfzrE8S+KG8S3lvG2HEKsgYJt3Z9qavfUl2todvpOl69rWn2+q3GuRrNcoJDi3U49s1vWehX9qskp8QQCSXALG2HOPxrza18dnS9KgsYIYpZIFEZVgQePxpr+PJJCC9jBu68MTSs2VzRPR7nT9aCFYfEUcr9lEOM/kazJP+EvtiTFqNszYxh4zz+tcnZfEGCG5VrqxBTv5ZIJrdh8eQzQCS10q62jkvjIUUpc0RrlfU17vxz4gsLCGO58O6NdkAIwVW4A7mkudX1J5p7m88O2KT3sahFhm+SQj7ox2rN1TxLAotp49NnaOcf3sk+u4VC10oCzSMixRtmOON8nNYOty7ky5S5/wl3iKKNjL4W0+OGJgrPJJuGfQc1y/iLUlvtVlkWCGAIoQpD9wMTzir15qMzW8rSsHgGCi9QH7f41zbj/RGbuzV9NktDmTxEl5I8DNK60pR+Zi3zFLhCfukbTVhAWMC99oFQ6iu623enWpLWQGOGUnog/OvcT95o4nrTTJL+UyX6RLyFworrvD3hZdovrhXkvSw+zxKcKn+0x9vyrK8LaM95eNqFwAkS8RluP+Bf4V6Tp4jgi2pHIwxj5UPP514GZY53dKHzPRweGSSlInsrHyV3zP5kndj0H0qpq8xjgLwDBQ5O0dasXmqRQJmZLiJR3aB9v5gEVlf2lZ3iFI76CTeCMBxkcdPavnlds9boZeqSxanbCeFiJolzwat+BtZa9ne2n5fPXufrWPPb22nW1xPHdYDo4KOQACCBx+dR+FLfyr6G9trgMAcMG+XP0z1rSysTsz0qaN7W7Z1yInUg47GuQ8T6T/AMJBoRhsZPsuoTh+F4SbaRlT6E+o/Gu+YCe3ww+8MVwd+ZdO0lrggh7S6YN9N4P9amDs7obR5HYwG2EokQpIjbGVhgqR1FdZbX6rp0O4YD5XNWviHpKW80Ws2yAQ3uPN29nxwfxH8qz7OD7V4NeVRl7aXJ9cGvtcDW5oXj2PmMfRvL3u5bsZlmmktHPEq4B9+1QzXhGlzW8uRLEcDNYkV08NwkqnlTmr+rTJO6zx4HmjLAetd3tbo4XQtJdhLW9msNP3xsQJHKN7jFQapqJlgzGOCAi+5PWodQk2eHg2fu3GD+K//WqLToVaKK4l5SJd4Hqx6D+tYe0d+Q7VRiv3rR1Ohg28McIOPLHJ9z1rrLOba6qwBY9F/qa5HSz5MIdlBc87mPeujsJfLQyMSzngEivRhrE8Oq/3jbOjfD6TIOvOelR6PEt1ay2LHas64Ric89j+Bpbfc+luDz396p6bN5FyQqMfYcfiKnl5oSiaOdpxkc9eaSpuXV3dZFJVsgcEdat6XLLpkUttDJkTDeWI5GPStTxVCIr6O7UYW6XJx/fH3v6H8a55bhhqUWBkBGNfEYqdWMnCTPtsLRo2VSC3OE1ljP4lgKk7ixJyfeuuvZMWVspOAWOf++TXH3ykeJbZmPVmrrb8j7BbepJ/9BNeHiH+9hc+hwrtRkjV8MHzJ9UcNnagGc/7tdD4e8OXesqYoxtiG8PK33R+9zj64qj4D0PfdXbamTa2txErKSdrMAAT/Kp/FfxEWEpo2jxG1smygKDa7nPOB15rCcXObSOiNVUoJvc6vUfEFp4Ps9P0+wUXEk0q2n2liML6muB8Y3iTeKZY1IYQqFz7nk/zrmZPDGvtq8F3FZtHao4YrLMS3u3tUd3dk3cssjFndixb1ranRVJWT0OVVPaO7RPfzL5RFVdCnXTtL8RayV+aC2EMTY6Ox4/kKrXMpmjZjwKbq8raZ8MorcEbtavGkYHr5cQAGPq38q2px5pWM68rROTsm3Wk/POMVf0Aj7O6HHzN3rJgbZDKPWr2nS+VGCG28969Q8s6cLg5qhGBcWN/u6MzHP0q3BLutwx596pRkQaZNn+Ik0DM/SMJaSMe5xTLY+Vqkq/3lJH1HIqW1jMWnR5/jOah6avG394YpCNi2kK7nRgSHMqEex6fyr126lW4t4LhOVkQOp9iM15HAi2+yMj5ZlBB9Hx/UZFer6LF9q+H+m3itu2hoW9irEfyxXjZrH93GR24R+80Jr/iSbTfBl5Iz8W8RMYP988L+prjhFFH4F8M30KnDJLA5Pdsh/5s1L8Srjdp+k6SpI+3Tb5MddqnH8z+lacWkSwfBmKIssjWN7vDDujcZ/8AHhWOHglRXd6/I6Oa9XyRW0yYNPH6E813+m3KLf275xjK/gR/+qvKrC7Mcqhjt5616BZ28lyUuLaQNGmCcd6ctGpHfBKUXE7h5UxhuKbvTZlX5qosTTJG6BmVgDz696kNtk48tlGMgZr0E7q55LjZ2LCsrLnJ98UxygOSWB7YqERsq/dK/wA6BFK5+WNjjvTFYuLLx1wag1MGbRr2PdndC4x/wE0GObYP3bDHemiGaRGQqTvUjHpkUxPY8stQW03b3jdl/rUyuCgqG0Bivbq2bjIDAe44P86FJUsp4wa0PMQy5n8s9801NTidDFLjnvUjFoF2ypvibv6VQvNPhlXfBIPpTQmU9Ts0kVnjcH8a7Dwxp19ceG4BLI1pKgKjcAeB0JX6Y9KyPDOiI9y97eEPHbLvWM9CexP5V2GnmQaaCxJluXJPtk5r1cJSlFc76nLUmtjI1PwWmvBmuNSkiQPu/dRgKW2gE8n2rl/+EBvdJ1PzrQnU4SCo24BH1Ga9PlQRwrEpOAOcVxetW9/p9y97aSyeX1cDp9a7XBS3MuZrYytS0HULaySaQCINnMKsGcD1wK5HULDUftLTixuBbx4Ak2HB9816HfRSarpEV3DM8dwPmDAkc1N4Y8Yyi4GnaqPnztD+tY/V4RfMi1UezKvhi6/tLQrUO+PLyhO7GQD09637i4S1gLsvTgAdSewFblxoGmX0GTbRxsTuDxKFOfXis6Lw5e3esRWx4t7dfMSY8hmzxnvxVVKns6bkEY8zsdDoekQaXBvnl868nAeZQcbD6D6dK2oGdp8yAkAdD1qHSPD0lizyPKZt/cmtqG3VJCWC5IIyK8B3k7s7UrGOWM2uQpkkqwxV6bWoDry2GGaZldty9EA45rOgdT4njYNgA8/hWJDrEGhXVzqmoo7yyEkRL98jPyr+tIV9T0KOYFhn8K+ePF9o2jeLdQs1d1jWUvH8x+43zL+hx+Fe6aZem/mS52NGJAMI3VeOhrzn4x6Vt+wavGv3820pA9Msv82/KtImyZ5o85kPMpPsTUTDPO4VGd+OGx+FMYyAcsCKuxQOXGflzTGLYxs/M0M7Y4OBUXmEtjJoGS7pguAfzNJ5sox8zDHoTg00XEqHIxxz0qKbVL64JUyAADPJApDuXY5IiSZ5Jk44MYzz+dR+CJiPFczpPHE/kOEaUZBO4e9Zb391NJyPMkY46ZJNMjju7O38txHGOW/ejB/+tWkJcqa7mco8zT7Ho+sah4lVrf7PAsECEmW4th56t6AocMBXTaDcXdxocdxemAyzEsrQggFBwCQehJzxXjvg3xF4huPFVpptpcb47iQApJ8wRerEHqMAE17hLIDcBR0HOPbtVx11O/B0ryc30C5HmxNETjI4HvWZctKdJt5s4ktpNqt3BHIq08+RICMr3PdfeqU7lbK8jJ3KyiYfVf8A62aps9eMdLnb380WqQ6bqSgf6TaOGx6gZrmI7lZYZUfrj5fepPCmpi68PSWzkbrWWRo/dGQk/rWPHMQOvWlexUY2ViprWmLd24cZWROVYHkGtTw5cxeKdNm066WNdVtRj5uPMHrTJXV4wp5zXMatJPo+qxapYP5c8J3cd/UGtIVHB3Rz16XMro07uzn03UXspVKyJyvc4q/Y6gXjaF+rA5+vrVuW0fxokGtaaQVnUCQZw0Mg4NcvfT3Gm6ncWt1EYru3Q7h2OeAQfQg5r0JKNSKOCnUlSloLNrcgm8uLaFiYlMjOCRgke/vVnV/DEXifwh9vEyx6rZqfLB481RzsP9Pf61h6SkdzeypLIFJA2k9M11Et4kOkpAUUyKdu5T1FcNXSeh6dCKnStItfDLxDca34Xms5pN9zZuImZvvGMjg/hyPyrsmAGEXAB+UD0rxfwtqv/CPeInntmDwmdhIB/EpOMflXtdsBMn2hPmjPCH1Hc1vCCSucFSbej6EjbYY+O3ArfsUazT7O0nmxt8yE+/auSvdUjs9StI2KkZ3sD1x0H9fyrqy6+WNjfdAdD6qa5q8ruxrThaN31ML7R/wjPjmFUOLDUuq9lauht0e2vLqJvu+aCv0IzXJ/EFwNOsbpOGjuOPbIz/Sta48RQ20em3k+FhvkQbyf4wDkVzHS4uST7/oeU/H3woItStfEMC4S7H2e4PbzFHyn8VyP+A14sZJbMrtkZAGzkGvsTxTpMHijwtfaaxUicYjfqFfqjfmB+BNfJWp215ZySoLZX8pirgDJRgcEEexrCpHU8ivTadyvc3TrcLMSSWxhh3zVmLUWkvFhfDJnaeKx5L15JYo3O2MEMV9DT7CWSG9kuVTzGAJAHPJrN09Dmex09zdxXr/Zt6Q2lvgbiOePStKdLGe2VhbXEsSoFPzgqB+VcLeXMyljMvlvKMhR2HrV/wAO+JbnRjIikvBJ95CeKnklCOhKS6mpZaZpEUN2bm1Zg74ijB3Nge9WfDVpFbeIVlhspbdER2w7ZzhTio4dQe5jMtvBhRk5RcnrUltPevIxidWY54bg4ocuZWZqoIW1nuYmAWxKjuS+a3JJHbw07sMFrhQR9Aa5iW9dGKSOwI4IwRitYyCPwP5gJObsc5z/AAmtHJtWFGlGLuRalI01ji3DLOh3KwPeqMxd/C9o0jF2NwzE++KqLqEe4gt07dKnvLkr4ctdiABpXOM9K5qt7xS7mytZ+hl6lcbHCRZ2YyDnNP1hiPD2lgk/MHPH1qlLN50JjUZZDkEdxWnqTmPSNMDISvltkgZxzVNWlH1/QxjtIwv3TL5MQLyP3rp9cZoo9Kxx/ogBPpzWDAkjSoUt1BDZ3YwcVs+ICZF09ACdtsvPoc06us4r1Kh8EjJ2pd3BjlYpOPutng/hRTLiBnvVKkg5wfrRWuvRmai2aDICoZQ31phiLDoK7210KziDAkFc9Cefwpt3pdgrHyoURR/E/JNL2h0ezZ58bRy/ykk+gFXoLFzH+8jVP9pwa66O2s1xm8ihAHREyalae0hUGLfL7s2c/him5i9mcpq0ejwWtp9huLi4uimbhWh2IjdgpzzWMqbgzeVk9iDXoaX2ns+JoVB7h46uwQ2F+wiht4ip7CMDP40lO24Onc8wV5gwXyXce1XdMRo7vzrhvLXPGTnFdhe2FqyOtjYyNKvJIGMVRtNNvHvE+1RQ2wIyTIMk/hUyqxJ5UmYf9kveX8k0G58tuJB5ApG0S6gV5PNRVXnaz/NXqGkxWbLJDJZ2/mumBMVH5j0qWG1hs2JvLWGdXPyKSOnrWX1hXL5UzgZNP0qSD7VDeyJH5GWQjOyT6+lJ4Qur55ZUgLThvl2sxwF7nFekXi6RcWi20VhGiyfNL5pG0kdAKqWrRW8Ti1gitkKH5UGBke9YSr6NbkOKRXmjuzpxSOMKsAyox8241y81xNHbr5rEzzPtVFHPXH6mtbVPEl2+nkW7MsLEKztjlvSuZt/tl3rFuLR/NumkCpg8A1FOKk057Gc3ppuat9+5jjslbcIM5YdGY9T/AE/Cqdx8trGvsTVi9gltb+W2l2l42IJU5B9wap3zjjHTGK/TaahCjFU9raHx03OVR8+5mzENG6N0Iqbw5ps2sSxWyK22Jj5jAdBVRwzyhFGWY4AHc10OkvPDG+laXJ5McZ3Xt2vVmP8AAp/TNeRjsS6Mfd3Z7GFpc+j2O3gtdM04RRX2oQW2wYWMyhdtawTRGiPlNZSAjOQ6sT+teL3OlrHqRaMF8tkMx3H8zXq8UwXw5EJ40chcfMgOa+XmurZ7MbIpX37u9WO0gkUnnzIpCFH61GLaS7TcyiYN0MiK+R6/Muf1qvY6RHeXZSylnghU77iVZCE/3VXpXR/Z5ltWlW7lwThA6KwA/IH9ah+RR514ntks9hSCBWfkGONVzg49K67w1pl7ZWsQmunUyKGwG3AZ7FTxXPa9aSXmtWVhLN5ixcZVAoIJzj16Vl64l34f16SSxuZbdWxIgVjt+mOnXNaWbVibnsltO8SqhVUJ4AHEbfT+6f0NZPi+3WXwxqcsZ++m/pyGHUH8qpeD/FcXiTT3t7mNUvoVxIvZx/eFS6vO6wXNm7FhNGRyeWGDg/UdD+FZJNOxXQzzCviD4cmDglosKT2Ycj9RXJ+BnF1YalYN1eHIHuK6PwHOZfDTwE/NGSK5nQyNI+ItzbZxHJIcfRuR/Oveyqrao4M8vMoXpc3YwZkMcrL701m4FaGt25t9UnT+65FZzDK19BJWZ5UHzJMZqUm7w1cJnkTRsP8Ax4f1qW3mY2tugGAoDH3NQ3ID6Vcp7BvyNFjIJIkYdK51/F+R0P8AhfM6OxYuwZ2LH+VdJYyl5V5+VfXiuWsXCEE8seAK6KwWRXVRkyNzgDNexRasfPYmPvHZWZ/0fcDwfTpVVnlN3iNEGOrsO31psU2xVWRskDiNDj8WP9KiuDJOfnYJjkAD5DTSs7siTukjYu7RdV0WazDb7iL97ERzlgOmfccVxFuo89nJxiM4rZm8aWumKohjM9zFwCG+QfU9/wAKw/thvJJrkqqNNucqgwozzwPSvkM1dKVS8Hd9T7HK1UVO01ZdDh9UZP7dsyTyC1d7pt3pNhp632rgOsGGiTPVv6151q7pHq0LyHGDx+ddBd2Vxr9pZ2unIJpFYs2D90Y6183XherB9D6TDz5acu47VfE2r+K9YRLEyxc4jSM4OPUmu48L+DodIK399cG81B/vF/mVPofX3rN0mzh8M2QjW3RLlh88rgsx9hitK0vdWumLW6JMqnkkBB+praV9omSd3zT1Z0eoEJpV3KMApC54+hryaa182QFhwK9C1PUNVj0e5iuLWBEdNpZZASMkdq4yYBUJrJprc3hZ6mFfjCeWg5PAFXfiZaJp9vp9k0eFsbSKCMsGBLtl5CD0PYHr94VNoln/AGp4s0+125Vp1LfQHJ/QVg/EjxTJ4j12NDlUs/MjKdg+85I9eAv5Vvh1eVznxL0sckDgY9atW8jLbvswSvOParWn6Zb3+mytEWe8i5MROAy+1QQizST955sbA4Ix+feu84TW0i/W4spYmOJEXIHrT5ZIpLGRPOQYGCScdKp/YdMDLsnkXeMhwDj+dRHTtNiZhPdkEHsDz+tICWO4EqqAMIi4FRuQ11E47HFS402JNsbyOTyDtyKmiigMby+UdrYWEHGd3rTAuvKkunFlPzRofqGByP5V2vw18RS+RqWiSqGtbtBcxZ/hdRk4+qg5+grzU362rpF5LybhuI34B457Vr+F9b/s3xLb3fl7YbUZeNehUjDKP+Ak1z4ikqtNxNKcuSSZsahL/bnxICY3Q6ZAV/H/APW36V6b4XsE1DwVf6eTlpNyfQ7RtP5gflXDeANFa90TWNePzNNP5QJ64HzH9SPyru/BEjQ38tuR8rxk/iOn9a8fmUa0afRKx3x+ByPJ7q3kDsuCrqcEeh9K6bwdrU1lP9nclo27GpvGumiw8WXW1SIrjE6cf3uv65rKskEd1G44wa1a0aOqD2Z7FYSF7QFWxg9MVZL+rHNZujSxvp4LbyeMbBmibWLG34l+0Rn1eMiuik24I5a+k2aUZVn5HSrQwyjj+lZdrqlrdLvhYuOnYVO+qW9sP36zqPVYyR+laWZiXSO+TSJ8sm7r9apLqcM4BgjuHGO0ZFON0VyWjmCjkkrwB60Bc8u17Fj4pkYDagnZD9Cf/r1BcgpNnsaqXerf8JNY3Oqqm0S3Emzj+ENgfoBVmOcXmmxyjqV5+veuix5ctJAJmRdrDKH1qneCJF8xSVyelTed+7wfpWXqEwMgjU9Bn8T0rajDnmkZzlZXOj8Psf7AdmcKbqU8nso4/pXSQapaxuoVlwgwN3+FcVoVrJqt1HGJGS0tl8sFT971x9T39hXoFhb2mnQFgsUK4xuYgE/UmvajLTQ43uVZdegVtqyxbj/z0VgD+I/wqn/bltI3l3cDwo2V3H95E3/Al6fiBUuqXMN0zIs0E6Y5QkOKx4tEmCPPbSPGD82wfMOP1/WrVxCvqOnWUSxwXMLQZyB5o49RTUXRtTmCDyN5O4SLKuR+tYOvW86wLcslvKnDbmjGeT06VX0ZJrtm8ieCJ1G7YI85H6VN31Ksj1rRHeKP7NIxkjxhXp+pXc9jdW00TlUZvLb056Z/EVzGkxarbOrRtBNx0X92x/PA/Wtm61Fb61ltpYmguVUMEcYOR7UNKWjFc27Dx7beQ0V1+4nRtrj3FdJZ3yXcAuI2WRGGcivDPEySRaik2SouIg//AAIcH+la/gHxl9gvGsLxybeXhWJ+4a8KpT5JNHbGd1c63VL9dOe9vi+I4oXc469MY+uTXK2l1c+JNci1OaEr5mGjgHOzkhR+XzflVvxpdL/YF7g+Ys8iQqAfvZYNj/x3H407w9CW07zXvjBGoxKIkwx9gf8APFYsaPRtJfyhHDmPeOAic7R7n1qLxvpA1rwZqNqF3SRr9ojx/eTnH5ZH41D4ekYw+YLc28J4QN94j1NdFE3B3YIJ5HtTizVM+WnVc4HPvmozGB2/Wt/xTo39ieJ7+w2fJFKTGcdUPKn8iKxmTPatjQqvHkH5R9c1TWxEc3mgsMdsnBrU244wDikKBjz+VIZUdXHOAagkj5wQpY+9X2i4O1RmqzKQTkc+tA0ZUokiJeIbWU5BB5zUtr4g3AQ6rAXXp5g+8Pr60+43q3yDPtUEFjcX93FaxwiSaZhGiDuScChXFa56V8OdHtDJca1b7HTaYYnxzk8t/Qfia61zi6Oeu0ml0jR7bw7oFtp0D/6hPmZjxIx5Y59ye/tSzQsMSEYyK3Wh7tCn7OmkUlnEMokK7o87XHqKoaipspgUbzLc8g/7J7VZJAlKyHCtwc0ph8yye1f5mTLRn1HpSep0RRk+CL1oNSu7CRskAx59scH8RippHKSMvYGsrSCbfxOxB52FW98dD/MVoXrYnb3NRe6NFsWbSXzJhk1l69iXcg6ngVetPkRn6YFYk8/m6iMnIAJqlsRN6F34c6tf6b4qext4nns7kZnQHAix/wAtMngY6H1r0rWvBGn65eQ3eoSzGUp5YERCblzkAnGTiuK0q1XQtNsrbA+2apcp557hQc7foP516t5hn1O3XHCISa7oRcInk1LOWhz1v4Q0PwpE95a2csr4yys28kD2PWqGv2mleK7K3urNhA8DbHCKASp7EeoP9a7LVDEY/mljQg8BpAM/rXMTaatndnUbZCFYYniAyrjpuHuM1pBX1ZKehzfh7w34Gupja3FnLFdqSrb5TGc+23ArvJ/C724hk0e/khEShRBKd0bAe/UfWvOPFGkTLqf2qzwN5BOGAwex59a6zwZ4gvIbaO31GaGVD90rKrMnsQDVTTWqIMfxX5yRw3E8IguDK2QOuOwP0ro9G1r7R4dsZ2P3Ha3k+narnjDQxrejkwlfMT54m7Z9D7H/AArkPCcrNpGq2UgKtEVlCnqpBwf515s4tO7PXpzjUpadC140vhLZwW4bJEm4+2Bj+tYV7qMtzYaRaZ3LDHLge7NgH9DTNZuDc3xPZQFx9BTtNjjbWR5jfJbINxHOMc4H4k1l5HZFKMFc9V0dP+JP5IydsakZ9hivEfjDoaaL4hi1q3Urb6mCZCB92ZfvfmMH869u8OyNNCC64Mq8D+VYnxA8PDxN4R1DTkQPdxjz7fd/z0Xt+IyPxqZxurHlzV7o+c4ruxlOX8gsRyWUAmnrHpqgskVvk9wcVkw2qFyGXkHGD1FWfsEJH3BXHexzqN+hPNYaddN5kkcZfpnf/wDXpI9P0xAR5UJ/4FUP9nwDqgo+wQf3BRzPuHs12L1sLaylEtrthkHQq+KL2WK9mWeeRXmXo27kVQ/s6HqEFRXFtb20XmORGM8Gp5U5X6g0oq9ia+1CfejG4BGMfdGa0pb1l8AJKH+Y3mM7f9n0rn5obC4hVxesH9GGKvT+Wvw+SMTEj7ecMO/y1skcUnrcx7meSQhnkLfUYq9qBA8OaarkhWdzWWyM0QBk27em7uK1dcG7w3pXloWzvwR9eazkveivMmL0ZWto0EkbRxM2Tjg5DD0rb1BTFFpUKw5QoS/qoLdK5Kzu2t2HzlSDnFb2p6jMqaaquR5sQBPtmlUhLniODtFlEmGHUJ4lJJRztPtVy3vUkOyUKccAsazIWSSaRBGRKmcvn7w96VbYCUSlsEnHHIFXKKvqYS3NOKCCZn2s27O7fnvRVN3lspgACVI6gcGip9/oHvPY9kk+H13cqQ+sAA+iYzV23+HdssPzyLI4/iLtXmNncareWMl++pPHbwvtZ9xJBI44rQ1G51XQryCOPXJLrzoEmLRsQF3dvrSbV+W52KaPSF8FRQOuxoT7OSc1bXw4IyNnlZ64U8/ma8qTxbrWdq6pNlPmBZsn6U5PG+uwvua/LrnOMAg+xo5ClNHpN94daQbktR52ck+bncPfioY7G7geOE2o2EEEhgQv1ri4PHuqMdztGepwq4Bp/wDwsDV0hRC9uRuO5hHtJ+tS4Nqw+dM7ldBlhh3QxLICcMVf+dJ/YbC7877MrKP4Wbk+1cNF8Q9X3PukiAfo23p+FWo/iZfx7FkVNrdWUZxWLwybuQ+U6ifSJmkV5LRwc4XyznFUp4oLe6jVoizZ58xQMH3zXMX3xE1C5kKRttVTwQcZrHufFl7NGVlw0hPBNXHDR6ickjv306Ewbbu8thltwbzQMe2K5jWNRt7SRoW3SKn8Ub7lNcsdcedvLeIMQcZq0t95SgNbBs+tWsLFO7Jck9kRTeI3mi8qDTiQpLDPQH1xWTb313a3f2lFeKQc5XINbh1WJEytoue9I2vwcAafGFHU9zWypRtYyaKNprt1LOsdyjyKTtUheRk/rVq9Z0kZGGCOoNX9M1NLy4EUdqqdWLegFaV7YQXsX7xcN2YdRXo4bMXhl7KSvH8jCplv1j97F6/mc3oUS3Gv26vnYGy2PSuv1m4hBaGyhW3jc4CKMACsLSbIWeqMEkjmULncpyQT2PoeOla0mZZtxBOOlYYusq1TmWw6NJ042ZTECtdW0IxudwPwrrdTR5lgsYifmxn6VzGlj7V4riQcrEK7yytg97LcN0T5RXFNmyEjt0srOO0h4z94+tackQFiE44FUoVMt4XPQcCtORgcj+6KzKPP5IBP4zJA4hjGfqawPGZ3aswBJGwEZ7da6iIiO81G7PV5Sq/QcVyHiDMl2HPdf6mt47kMseGQ9pqMOoQtta1jLSr/AM9I/wCIfUDn8K6/XrpX1LTNpBWWUKCO4YH/AOtXNeEsG8AYAqw2MD0IPBqeWYt/ZcaEu9pKU56nY2BUyWtxrYteBt0F/qFm3BSRuPxrA8WA2HjOzvFG1ZBtJ91b/Aiup0yFbPxvcbTmO5j82M/3ge9YPxHi/wBGgnH/ACxuME+gYf8A1hXTg6nJXjJGVaHPTcWV/F8Q/tYzL92dFlB+o/xrAjOTtrav5v7Q8M6beZyYwYHP6j+tYK5WTNfYyd9T5ukrR5X0EnX91Ih6MpFVdJm/ciPb8ycGrd9KFQnpxWRpkjSXshUfuwMk+nOB+prhq1VCrE7qUHOkzrLOVN4MmXx0VeP1rprOd2UL/qx6IMfmeprn9O0y4mZSI8D/AGjivQvD3hiKYhr6VnX/AJ5rwPxPWqrZvh8Mnd3fkZQybEYtqy5V3ZT/ALThtICAGuJAOEjHT6noKr61qFotvb3El18jld0YBHUc5HfFemnSdMFibdbKFY8YwqAH868/u9GQ6tHpc0T3AjzIi4Ayvrk18tjM5rYv3YvlXZHuwySlhIKXxPucD4nuDbyXV7a7Dayf6kk/MT67fSqHhvXrhvMW53OVGFGMda9Wj8LWca214IFkMisMOchDnpj6UR6DbJAwS1tsO2Js8YPauGOKuuW2pvGDueS3emjUpi08jKx4IXBFW9N0uayYmO5mGRgHOMCvWrfwvo80Lq1tayTtjDI4UJj+dTWfw8smuXkuI0IOML5vA/Wto1LrU29nY82Sxu2O4zFvqa0ba0uYwP8AGvUovCGjY+W3j4/uydP1qwngzSH48j6YkP8AjWimhcrPK5o59p3D5QOuao3XERr1HX/Cem2Wg3t1CjbooyyHzCea8tvsCNqyqu70OmirJjvCYK6xNcqSphT5SOuTx/LNcB40YHxnqJAAzLk4HfAz+te2fDXQLa70K8vbiEvmfYG3YAAUf414/wDEaC2g+IOqx2rBoVdcENu/gXPP1rbD7HLiNXczLQ3Okmz1JQnlzZA+cZIB5BHatm7TStaXzWX7PcHq0ciEH6gkVhX6qmkaWFzuZJC3P+2cfpVEfWutHKaTWtzZTFYJQ8eeDuXn8M1ZWxtXBM7MXJ+8GUf1rEJPqaM0wOjjbT7SIhcMfRpF/pmq0WqM9ySXQInRY16D6msUjNaulRAQlwQADuY/ToKQETzy7kkcnbhlANTaWGUzZ7oajMZWWM3DDDMSF9B2q9CoR3IGM0dAPd/h4unXvw+i02yTyb+2V5ZYwciQMctj1x29qrkT6U73Fvu8yNSQF7j0rTfwzqPh+8tdVtU8qYIrEL91+Bn/APVWneW9vPPFdwkRpON23+7ngj8Dmvk41W63M+57HKlCyPO9e1K81oRS3aAGEELhcHBNYyHaRXpZ8EwTQSr/AGnHJJtIxlev5+teaupjkKsOQcGvXqpc911FQbcLPodppfiVtI0uGQQiYO2xgTjoKsv45M3B06Pb6M+f6VR8PaE+v6SYUlWIwsXywznitOTwDOkQdLuN19kPNbUeXl1MMRzc+hj3er2l2d39mRRt6q5H8qu2viiG2jWM6XGyj/poSf1q5F4AldS0l4E+kf8A9epU+H7kcXoPYfu//r1v7pzrmEj8X6Yy86dIrHrhhWB458fQ2Xg6/W2t5I5rhDBGxYfKW4J/LNa954GuoT+5uY39QwK15L8VY5rG8sdJkCiTaZyFbOcnav8AI04qLegpOSWpqeGrdrXwfYQvKMTo86xnOQWbt7YCn8aueGra7vLyfTbW2luZQS6pGhY478Cq/iZW8OeINB05iNsI8h8dMFFX+Zrv/hglxpepalqluQGcLAARnIHzMP8A0GtbXZxSV5HJ6poOsaVue80u7giPV3hYKPxxiuRd2lkdkPzPJhf5CvqT/hLJ+k2no7HjgHn8K+adWvoJfGeqyW1rHHGLmYxQqNqodxA49B1rrw65WzGrGyRr6dffZ7JrTTnCuuFMvXaPQe9afhPWFvZprS7tEFzGT87/ADsce7ZNZVpapbWMSg8gbmOOpPU1U0G78nxZlT95iDXoRurHK0dzrGnW0um+XLbxm4uHGJAoDL9CORU1pYXVsqrBMJOCuJ8+n94dfxFTzKJ9Qiz0jXd+daW3CJ6CtNhJHG6qlxeWD2f2BGLynGyYcH/gQHFcX4Z+2jxEEto4lkcMoErEjPpxXqGqxNtMiDkZYfXFea+GQV8RwvnBBzUtBsbsPxCmtpTb3+kBWRtreTJ8ykdeDXZ6fq+j+MNJMVncD7VCAQHG2WJvXHp69jXL+K/DNrdrJqsU6QyhcyKf4/f61wekpcN4ihNjdtbXWT5MnbdjgH2PQ1F2mUrM9A8TwtdaRDJs2SwSMjr6HkMPpkVxyZiuQ3TFd1p1w+tPIs0Wz7bCs4TrtlHySKPowB/GuU1ux+xag0DKVdT09M152KVp37nRT2sak175llYQyFn+Z5sfQBVP6tXTaHc6KTHDc3U/JB2CPgn864WG4SW8aNXU/ZwITz07n9Sa7TRtLdoRIqRTRjl3QhsfXvXE0Wej2M9mSrQiV36DdwF+grfjQ/ZlcjrzXKaYqJAGZFRTwo7t711ccgS2VGz0wE7n/CpRqjzP4t6OWey1mNSVK/Z5WHYjJX+o/CvMfJBbPSvojXLBNa0G8sJ9qh4zsJ4CsOVP4ECvBHt2BI4JB7HIz9a0TNYlD7OOvc1IIAM5A/GrBhkyB1/CpVsLiRcrC7L646UyjPa3AHQnNV5YQOMfpWo8JjOCx460wEKcK6Nn+8KVxnNXVsHfqRRplzfaNqkN/ZSiOeE5RiobtjofY10UzKV8sxQqPVByaoGwl5IQ7P72OKLsNtUdhpnxBtr7CajCtpORjepPlH6en4/nXUxYewDIyuj/ADeoNePtahWOTx9K2dF1XUNO+S3mHk55jYblP4f4Vbq8qvI9OhinL3JHXznE+BuTPqcjP1qwrM8ALLtdejDnNUIdWjulBuLdoW/vJ8y/4iribfKLxvlf7yHirjOMvhZ6UbPY524QW/ixGA4miY/iCM066l3Tk55NVNRuHPie3RmziKQjP4VGZC8+KkpPQ1pZPI0tnzjPFZPh2MXfiGNnGVTnH8qn165EGnRxd2GTUnghFF09w/3UQuT6AV00VzTSOOvOyNb7fHJ8QbdHYeRYIzMfQ45P6ivQdOu5L2QyMuFk+7GP7v8AtY/l/OvD7S9d9duZn/5bNvb6Zzj88V6lPrs+iaPbfY0Qzzjl25VF7sf8K7nqeetTrNXjddLkZGACL0WJSAPTBHNc5BoKXECyx29qnmg42KYfY/c4q3pUuma7GwluZNQkK5PmuRg+oUEAVeh0meytzHBfv5SfMvnRiQj1GQQT265qFoCPJvGOgSaTdo7KCkpIU+YXHH1/xo8L380N0saXdxGv92Jgn9Oa7Dx9p962keY0kEsRIZXEBBVvQ/N3GfyrzG38yG5G+ZwfVDtH6c1a2F1PoDTBOYAyzm4jcc+Yoz+OAD/Osa70xLTxIZ4VKpfxPC6/3ZNpwfcHH5iuK1DWNU0nw5b32l31zC7sAD5xkXPcFWyK6Pwb47TxNHDZa3FHb3rNthuF4jlccgf7Ld8d+1ZThfRmtOo4S0OXUK0xeQ/KgLt9Byah0m4PlvniSd9zt7Zzio/E8jaVd3FiRtmklaLb6KDkn8sD8ar6dIy7eBkc9M15r0Z9A/eV0exeG5j9ri+8EA+Xd/EMdfpWjdXIS5kZiI/Ly3zHC49ST0rjvDOpLEskt1MIolQvJI7YCgevoMV5H8VviPc+Kr54dOnmi0WPCRxj5fOI6uw9+wPalJ2PJrSVKXvFLxlLpM/jrU5dEkEllJLvDKMLuIBbb7bs4qgu3bz1rCsJyWG70rSM+0DAJNckldnMpq1yywz34pCfaq5uNuQwIYdRSJPvBPPHrU2HzlvcABzWPrd6sXlRmNZM/Nz2q/5y8cA4rF1SIXV38sihlAAU1cFrqY1p+7Y7W18eaNNHFF/wjVo8mAp+UcmrUni/RbcG3vPDduqZz5YAIB9ceteYPBJZyoz5U9VKmlLSXbZZ9zdyTya15eqOI7248ReDbjOfDqqP9kkVVn17QZYYbSLTJDFGDsQk/KDXGPFMFUEDA9K1bCxWe1Yy3G13GMKMkLWM6cfibNFJpWLS3uisGnXSQ0SnkE9KsrrPhucIL3TZiIxiLa5XaKyWWOA+VBHvjIKs2eTVO4hlWeLzj5kajA2+lJU4vW7+8SqtK1jVmazZpXs4TGknqcnH1qtamFW+VmLE8hulI1xbJAWC47bKWGxM4DlAueQFbpRaydzmbbd2RahdrK6whiqg9c8UU68A0/ytqq5ycqwyCKK1jtoUvI9TgtNJg3pC9rd2oVc27AqJmHbPXNXIdO1K9sLiK20pLGNjiJZlDhF9Aetdoml2WQws4dw5BKDipGjAO7aMDj2rgVCzu2dygjzb/hABJJBJO725BIl8kbi47EA9KktvBEIYJcPNtDcsEAJH+NeieWxJG1M44IBFRC12EkJ8zcE9a2s+5SS7Hm2r+D1F/KmlxXLQHAjeRcH3yBWQfC2rqiiSEKpbBzwR9RXsjQovLzYHuMVBcXmmwAo92gPX5V3E+1Vd2DlR53F4KsSGkfURKdufIjkUOp981VHgueaZhaRzkDkCTbj8wa6e61O0ZpVubSBldjtaSMA47VnSXemwvuQxRccoh4NQufqypKD6HPyeC9V8xty20RHGDIKp33hfUbC2892hmGcFUbJFb8+rr5/mw28WB0IQmp7bX5EkCoXDHplAo/WtFzGbUDhrayuXuyvksrdsjAq3iR42Yr9zqCetdTrct4pH2uWOSOT5lMb5H6CsaQooTEJO7ngVpe6I5bGKyTPMFW3csewGasNo+pMyolhMHxnG3Oa1IvPM+4MYUb5Syp0Fai2fk2zw25aXePvhipNJysCjcytHsLqylle7tmgZgAoYYyO5rTupvLt3I6gcVFtNoqpK7M/fc2SPxrM1rU1tdMmdGxuHljHU57Vg1zSO2D5KRY0RYka4aHJjLkKf7wB6/j1/GtV2EUTSE8DmsvQE26egBxgYq3qjlLMgZ54rfqeYR+E7kf8ACTozsF84lQT2J6V6lcQrY2G3OAByTXiit5EyMDhgc11yaneanZok9xIyKOATxSnG4JmvL4jW2uYliI2bwD7jNdHezCGPzSfkKls/hXmUoVNUhR24Zh/Ouu8QavCLaOyikDttBcqc49qlx2GmYl1OWxEpGCcn6msHXlIkjz1K1q2oaZy79Kz/ABAnzxMOm0irjuQ9iTwySJ8jtWrbQBdcuIkUlw4kVj0Ut836kY/Gsjw4+xmPpXTaUiyahOzcGbAz6YAwfzpTGiwVH9o2cg42gmM+qHqPwbI/EVzvjtPO0C/PXY6v+RrprjKnbtHmIfOjHqR99fxGfxxWPrMaXulXaAhlmXCn14ODRSfLJMb2scd4Ym+26Ff6eeW2CaMf7S8/yzVDI3EdxVPw7qB0zVoZeysNw9RVvWEGn6pOikmPO6M+qnkfpX2NOonTT7HgTpWqtd9TP1eUuvlr0AyxqjYOYre7OOTGMH3Dqa0p7c+T8w+Z/manPp8aeGpbjyz5kcqqWz/Cwb+oFeBUk605SWyPWpJUoqJ3Ok3e9I2z1ANd5olycDmvKvD93vsYCT/CBXoWgzFtuP514GIWp9PhndHdJcfKOay9fsnmt0u4SA8fytlc5B/+vTJppETjmrljcLeWrxSfxAg1xRfLJM6akOeDRzWb6RFElyQfTHT3qxYxG1RkM8kpY/NuPB/Crv2LZNj5TjjmpFtdoBYZz36V6ahHdHir3WQmFSMAKozk4AyaljWNhiRs/TjNSi3RuTgN7UqI0bEBR7Gr5Qchn2eMkBVIXuM9aesRyWXaAKXzGfgEEe1Bj4wD1qrE3KOrx7dGumZ1A2cBe/Neb6k4AIFej6rZKNNuCWB+Q4z2rg9UsFRNzSAZ7YrKojpo6o3PAiG50KeESn5J8lM8EFR1/KvOPihYJbeKvPijVI548HaMDcpwf0xXbeBr5bHWPspb91d/Lk/3h90/59ak8eeF11Pw9cNCD9osmedD13Dqy/iOfwohV9nKN+uhhWg3c8ZnufOtrWLbjyEK5z1yc1BSbgRSZIFemcA7NLTATS59aAHd6t2d2LY7ZFLRsQSo9qpCrdpdJblmMSu4HyljwKALgv445nkjt1WUEMpYZwPT9a6fwpoNx4i8T2UCQubVZUe5lCnZGgOTk9BnGAO9ccl4by6YNCGnn+UMOME8cDpX0D8N9E1DwNp1teXdwt1aarIUuYk+7gDCtnvjJ5/KuPGYhUae+rNqNNzkeo63cQX2hZVwrqwOM/hxXIW8BVXV5DtByufX0rqtZ06GPSpzaDOAHG49s9RXLWbGba8nBjYZFfMttu7PTVktCtf2Md48iTs7KWJxnpzXA61bR2esTwISUU8Z9xn+tehXVwI/NlkO1VBYn2615xdF9SvJLgfekcnFe5UekSaCbbOr8JKJNLnBbARwcA4znit5ViUbFbAAwFDmsPwrps8NhLcykxwswUZ/iNabhA4O8HvxWlNaGdf4h/k+XuAZwD6ORT0eePAE8wAGAQ5rMuJZ2LGKQcevQCs+XVpYAQbgFjWyRz3sdQ1xdSAB7l8ZHzbzk+1eDeI5pPFfxeaKKQyKLlbdGzn5Y+Cf0Y16FqPiF7TSb28LnMMTOOOrY4/XFeb/AA3t5JfEF1qJOfssDHPcu/yj9CxraEbXZjUkmbHxDNxqOuWMVuslxdSFindmOR/hXaaVfXumQiW2uI2M673iB3oH4BGR/MVh3eoQ6fqpkK/6S0RjSTAO0HqOemasafrcUEbeZcBZTycjH5Aiu+lSU0ru1jgdTl1SNzW/Feu2OnRXMmnJFFMSqyENsYjrXlWj+bPqc7SgCSRyTgccnPH516B4s8RxXegRabd36/6O/mrEeoDDtj6VxmkNarcq8LM2ZNuSMdq6qdLl1uYVK3M7WOtVQtlnOcLjBrm9FkA8Rox7ua6Vh+5YYOMVxtvP9n1VZAeA+f1roZmeyWo3SO56cDP4VowEmLOciqdnHv0+KQfdcbqiutfs9NnitpG5lbaCOg+tNiWhLeYKsvSvMdDhYeIMgfcY/wA69SkTfGzZ5rhNEiV9QupduP3jH9TR0Je5Q8XWk8F95old4Ju2fun0rmbPdHq0TrxtcEV6DqJW4idJMFGGOa4NI2XUwvo2KTQz0CxuWWWaSJijw3JkGP8AbiBIH/AiDXGatrj6jrTXUxLvgZ9yBXTadl72+hHLEIAPfYuP1wK5JLL7Nryo65kErBV9SvJ/lXm4xfC0dVDW6K2hZffM/EkzF3JPUmu30pY0BxPNGSPuxj7x9M1yqqNPvCX+RZiWUAdOeldDYajEuCEkc9uP8a4G0tzf2c29Eeo+GpJ1HlIrwKACHnYyOR7dhXU3GpWGkaU95qNyIY1H3mOS59AOpNcBomqX9zGqxQw2yjo7kuR9BwP51V8a6UbnRHvDPLPcwEMXds/L3AHQDvx6Vze3gpKJ2wwVXlc5Gd4p+JNzrBlsre0MFgx+YFvnkHuR29hXKLqkaqQbNSezbzx+FUivr3ppOeldtkY3sX5NXjOdtmR6ASHikj1uRFGImAHpIRVH/PFBHHBINFguXH1UsMrb4PqWNRrqZD7mtA59N2KrZfIJINRuSDnGeaVguaEmroBg6eh9mfH9Ka2uDYAln5QHXY5wazy+CN3+NaumabZX/E18tux7MKTSRSbMuTUWJ+VD16E1oWMheJXZQGbnArSvPCEMUDTW+pwTKoyRnmslXEUm0dBwK5q0layOvDQfNdnT2D4AqxeTLCheMmN/7ynBrMsJiQKi1i7Edu5J5xXHG6eh6eyuc5/brXHjGOObaflKIwGM/WtaCQNdAf7WK5LUdOk07X7OfcSHAlUnrnuPzzXS2L7tVQA/KWyPp1r2IJ2VyaM3K9xfFM5N0sY7YFa2lt9i8N3pH35QsA/Hr+lc7rEwn1uKP1cVsvOTYpCpwdzH6E9/wArvwy1bObEy2RjKSl87g8H5R+H/ANfNekwf6d4StZWAZnTGfbtXnGor5IAUYwvA9PSvStBUSeFrWPn5EA4rqW5zQ3Mfw2JtP8WIBJtA4Iz1r2OP51x1WRf1rwrULtrDxQJlO3YwzXtWm3K3ekRTo2QQCCKmaAivLJdQ02502XGJVIU/3T2P514bq1hNY3kkEybJI2KsPQivfL0NBsnA6YNcN8TdGSa2i1i3TPRJsf8Ajrf0/KiD6A+5jaNZnWfAV3a8GSIl4z3BHNc54UMf9qy2E4PlXa7ODgqwOVYHsQRwa6v4fvt0+6U/dDVyt/ENL8XN5fCxzbl+hOR/OraDzNTx/bTtrGn6o7eaJoPKZ+m5l7n3Ixn3U1mWkroAQq/nXX+NIY5/BrzqP9XIk6+2flb+dcHa3GYxXhYxuE9D1qFWXs7djrNLjOqzfZrh/wB0QQVHAPGK8fm8Py+a8a3G0xsQQTzxxXrfhyQC6JzzivKfFzyWvi7U4C7YjuHwPYnI/nXFRlKUnc4satFIfFAu2NZraMlQQZIzgt6cUtyFNoRbRxLKTt+diT9az4JhgbHbj1rdtreO4ljBKnPp1Fby01Z5ilYxWhu2KGQDdja3P61DLZ6lkhYwy+qmt7UY/sczwNLu2AFSRzz61mDU5opeCHGe4oi76ju1sURY6ivKxEfjUYsL5bpZHj3YOa311pwVykZ7nI6Uk+ss8pYwRAY7LgGtLCbvuZjw7elkZixyQ39KZJpq+YskduUOchDyKtf2v/pZKpwB931qw2tMi5S2UdieeaVraBdFCbTnnGRb+U2f72RUC2FzAjokb7mGNwNa1trSiUNNZxyAfw5IpX1VArMkKq3UKf5UW6A3cw7fSL0vtYeWD1arElheyweRJCFA6MO9aFvq7+W7NEp9AacutiRSPs2w+5ocdbiSRz76Ldqx+QsB3FEFvLbz/vY5ig6bc1sPqhjyWCnPYE5FTWGrfaZwixIM8cnFU79RNJlOURXVn8sbIQcAsOQaK2bfU7J0eOSMeYpPzbutFZJcuiBRse4/aY+eX477SKUFZMAsvHPHBqudWsZAP9JUZ4IBBNRNc2AIDzyAHnOKhnWmaO4Iu0HkdMc1FMszqWEkceP4jwax5LtjJ+5uPl/2geaebhZVxIS/epsxpiXkKGLDakZTnlevFZR05FDbJMA+3zCtINEiH/Rwfc0ksZcApEFOOwxRYdylFpdpgeZGJSeCznNStptmJMpawqfZe1S+Q5IAznuKlWBjwxORTAhECEY2oo/3aje0iK/cT64q21sScbjg0qWIPDO34UCMedlB2bVKL/DTbc+VeR3OCjIcoVAOKvXOlvEzHIKkdfSoxprMvXOKh9ikirIY3kMjKGLHLEipI0j2Ej5jngetWo9Nx24NSrpAUjbu5PGBVdAbscLfxyXeousYxuY/gK5abVbGbU41ETsnllI45FBw+eH/ABH5V2l6TaxXCwj/AEq4DRRf7OThmPsBmuHv7H/idRxwKcxMFGRkyMR6+uaqla5FZu2mx1WhYe0HOMZzU2pJ5tqrqfkD4NdBo3hWO30SEzbop3yMltwOe/BwPpVKRYDbTWUsojKko6eXkgg9jmndXOVo4q9OJiBxitzw3feY/wBlfv0q1P4QgvbZ7u3vS2wZIUdu/GKbp3hm2a7X7PqjpKuCpKjBqroRmeIWaDUwoONoqXSJmuAd5yT61teJvCk80gu5JgAVAJQcHHeotD8NrBtl+0qe/wA5yP5Urqwy1BCANoBqlrEInsXKjJhOeP1roJUigZQbmLccKFRCSf1qpfaRJDE0sNx5kcmRIAmMZ+pqFKwNHL6XKIUJ6Emu702OJdKeZiolXaDzyAf8/pXI6tow0UWjxPLIs5yfMAH4gDt1H4VPJeTW+o2QjXckw2TOT90Dke3qKb1BHRa1cCNQ8Y5jIcEe3Ufl/KsK5uvKsLsqceWS0eOoBXcP1rSuGku7d1jjJ2/NknA/M8dKzba3igjR/MF5dIwZEj5jj2A4Zj/ERkHHTjvUx0GzhfFFh9h1vKxiNnjjkkRRgK5Ubx/31mrYWPVrCxmYgyWxMcg/vKOV/XNaviy0Nvqto1wd4mjKOTz8wOT/AOhVZPhtNL8Kx30YyZ7g5Pom35f5H86991eTCKa66HnNc1flfTU5zUQEhPQMx2r9atQeXc/D7VoP+Xi3McuPVA4H6Z/WqWoxmebaOkfT60afc+UZ0YEiaCSF1HfKnH64P4VWGoONFt7smrUUpq3QXw1I32AnHCOVH867HS9a+yOobpmuT8FRG7sNXhXBktkS7C9yqna36Nn8K2PIEq7h1r5yvD3tT6XC1Pd0PU9H1CC+QEsDntW8IolAaNcGvKtAvJLKVVY4BNek6fdCeFTuzXmVYcp6kJ8yHzofOLdQR0qEOOpXgVYvTtVWA3VTlbfGpQ4JBzuHSvQw8uaCPKxMeWox5dTwDj6mo96BsF/qKrsJguQEf2U4NMM05XlFY9h7e9dBzF+PYTtGOO9KXRXyxAzxyayxPdCb/j3RY+oy2c/4VO+9ogVRRnqCaAF12VI9MwCMyMB9QOa8s8Q6mXnEStx3Ndt4jnkS0jGR8u47c8duK8yu5BLO7tA69znHGaxqHbQVo3NW2maJ7SVAVO9WTjqAeor1h1WSSVuCjMRg8ivPp7Ke90zw1sDGMQ+RvVcgN5p4P4HNdJrurX+k6xPHCYXhZVdVZOmevI9wa5q8Hy6FW9o7I5rXvhjo9xI01l5tkzclIzuT8Aen51ylz8OniJ8u/Jx/ei/wNd4/iy6ZQJLKI57qxFVpNeMnWyQH/fP+FYrE146XE8FfoedyeCb1DhZ4m+oIpg8GaiT/AKyH8z/hXcS6yST/AKKn4saji17DFXskyvo5/wAKv65X8hfUUcgnga+Y83EI/Bj/AEq5b/DqeZvnvlUf7MZP8zXXpr9uMb7ORf8AdYGrtv4h03dl0nQe8YP8jUPG4gX1JLoVvBfw10y1123nvI5NR8o7ykqfu+PVRyecV7TPL5tuttLayxvFhoykZaNx6YxxXFeG/FvhyxM8k91JG7KFXET5x36D6VtP8QfDLoB9rumdeQVjk5rz686taV5am0KPIrJHTyTXNzpEqJYtbxhOTN8vHoBXNRxFLkjAYOp4HQGpZPihpH2OWKx0q6nd0P8ArMIOnqST+lcCfE2peIb+0jgKWcbTiOaNM525/vehHFVGm20VGjNpto3/ABJIqeGrx4z/AMswCf8AgQFeaWOpfZ79ULbkY8H0Nek+Jhnw3e7eB5WQMdgQa87YKnw6ErJgz6lujI6kKuCf0NezKOxFCSUfmevabdQan4SZY1G6LBYfSqH2eEZLRrxzXPeBtQmbSboxFjGQFLsPvfSt5Zt7bcgjpyK1pbGGJSUgeOLbhY8Ke4qq2nwljuhUK57mrbuFBw2CD0xSIu8kDrnBHOK2OWxzPijwrNrOjyadZ3CWwdhuZkyGA5A45HOPyrnvDHhS+8LQXMV+0WZ5FKmNs7lUdfbkmvR5HeM7lj3KOrY6VzuuXnm3LekKY/rWsG9jmr2UTm5203XV8gyfZbyOV0WSUfu2X3Pb2+tZup6deaSY45nRlkGVKOJFI/Wn+DfENhY6vJcX8hWKeHY67cgt2b244NdVdReHNQ06/uUKSY3yQ7CUK/IMcd+RXoKLijCLjJeZ5pqrB8yOVZ8AHI9Ksaf/AKNbQHbhlO4j681nn/TJSGJCKu9z7f8A1+lX0k23SxyEfMQCT61tTVnc5qh34XzdP85B95Mj8q8+mBFwT3zXY6ZqUtlbNa3dtN5Y+5LsO0j61y19DtmZgcqTkV0yd0YLQ9M8Naqb7wum25Ctb/JKh6+xrC1o/aEknGTtOQfpXH2U8kNwNjsobggHrXVK082lSPLGQmMA4pqWhL0O80qb7RoMEo+ZvK/XFcg27TLbaTtnk+YjvzWJpvjK/wBFtXtYtkin7u/qtO0+7kvpHurxiS3TIp8yegWNO3uJJLSTzgGz09RXOlNuqhsfKW5rqjEEst2McfnWFcQhXD8dc0SQ0dBGq2kWoXYRZGKrIquoYEoqnBB6j5f1rk1aTW/iNqE1vtxJGJoIyBGI0ZVYgAcDrXUXs5g0OR1J3GJm4/3agtPDUnh/4yXthdKHS6sftEBLl90bbSOTzkYIP0Nedi3sd2GV0zD8Q2VzbxQTSpgI+3Ocjn/9VSadcYC812PizSYJPCV60VttaFRIGDdMEH+Wa88s5tmMmvHq66nsUFbQ9S8P3P7sc1v+bHcq0EnzJIpVh6g9a4zw1dROFBbn0Fb0i3CzrLACwB5Ary5rW57MNYnBahZNZalNabRuhcqdx6+h/LFWbK0ZAWk0+KdPY11OvaVbXNzFqE7RqjqFdWO0lh7/AE/lWWE8Nqrql1dW7D6kE17FOpzwTPAq0vZzaMe5it8kLaCA9e9UHUbyAAeM8dhWhdGAj93dvKnT5hzVCVVR8q2fqK2TMGNJi8naI1znrjmojGCclcZ9KdKw4baAT6UsbjbnjB7E9aZJC0R3ZHYdqcq7AGOGx2xU8cilvugAVfEivCYYNsZfGdwH8+tJsLGfGxzlVKADkAnmqrBzcD0rWuvMUpC7xttGcpjv61XIVTggc1w1XeR6lCNomjpxQRcnHFZerMZ5liB++4X8zTZLiVX2x9KbDGZ9UtkJP39x/CohG8kdE5e6Z/iZ2fVIk3ZMCAf1P86t6MS+pxeiRs5/Lj+dNubdby6v7phkLlU9z/8AqFGmyrb72xhpI9gP05r2YK8PQle5NLuiED7T4hZ/4YgTWsjRD78bb8kq27gr6Y+v8qwt81n5F3yLe4Mglb1YfdU/hkj1/Cta7upBLYwFj5XksQvvnr+prsoaI5asuaT8huqoSisOckc/jXofhJjLoMa9wMV55K/nAKc/IpJ+vQf1ruvBNwrWXkk84yK6XuZw3OX8S5/tmY9g39K9V+HOorqXhkQFsy252MPbsa8y8VwlNQ3EffGf1qHRNf1Dw3fC6snAJGHRuVcehFKexN9T3y5ubSLZbXUqx+b8q7vWqNxaxyWstjcDdHOjKQehrg7zW7jxH4bmvmCq8Z3AL/CRWvoniCbxF4Pc2/z6nYkbkHVgO/4is1G2pdtDLtLQ6DpdzErfO05UE9wK5bxVC39rwXJ/5bIpP1HH+FdVf3cl3OEdQjpzIo52n0rH8UQNLplrcLyYpNp+hrcbWht3ai5+H96hIJSE9foT/MV5dBKFxXp+jzf8Sm7TAciHeFboSOcH64x+Nee6zp8NlqsyWpzaviWA5z+7Ybl5+hx+FeLmMHpI7MPLRo1dAnP25QvORXO/EKwiHiV3kVA80SSZJwT2/pUthqT2F0jqDlTV3x46X19YXAjyXtBnHb5mryqSfOTiWnT1OEFmqgOyvGv8JU7gauRgWjrMmoI8aoW4GCD6UrWxVjtVgPaoGswQRgEHqCK6ZQbPJkr7ElpqkOpM8lzKkM3Tcy8MKffaaFjEtrJHcoevlsMj8KjWwhNtJEIhEXxnHtVyyt7OGExXUHmf3XQ7WFJRaehUVpqY2SCFkgdT9KcdspDMSn1q5NFKHGyZyB03cnFWLOb7I7iSCO6WQfxjkfStLsOVGKkKFmkMg4OMVaP2fyk24BH3jnO7/Cp5baN2JEKqCegqezsLGTcsty1uQOCV3A07i5Sg4gAzuBJ9KhkRF3gsMj161eewX7UAZ43Xs3QCrS+GUnRpP7TsUx1DS/MfwovYOU5+HKzEq2V6c1OAQ4OTg9avvogifC3kRPqrZFRmzudnlKgmJPylTmnzCUTLvVBbcp+X3pbONHVtzEHFaEmlyrj7VZyxKerYI/nVM6eqk7Uk6/3qOYOUIICHcqARjGPSirQtoY12xtLIpA3B05/nRSuPlPcHsVZ8rGuQeMcU77HtO87QTwfWrBt90bubnDA42d/rUe3aygksPesUzoaEa1WMKTg59D0qQJCcgrn9Kifczg4/xpyK2RuJQepFMRIURX24UbugPSjeA+OOOhJ4oRf3+JJnYnouAKcVRH+ZfyFICMyEyZDBWH92m7xkkEkk8880piJUsoVTn+7Q0bQn5njXvkMKYCPcohAYnB6cUqzbQHXjNVHmt0UGWdPM7Ac0kmoOVIgtnlx3UZFFgLchM+R5bYHc1ECysVYYBPGD2qkTq7scMkQP8J6ir8UF2qr5zQ7u5HORRZAmyzGiBByxxyc8YqYSEv8AcxjuDzVMWUjN99V9jmpTY3O0MJCFz2NKw7nC3cey+nLZLBmUZ/hGegrj7ySOLX3LsAuQfxxwK7bVkMWp3MZJJVzye/f+tcTJuHiNmVUZskDf0Hy9+DUU92VX+BHY+BPEBubQ6LdyANEMwMfQfw1d8T6NNKTqFmCXP+sQdTjvXmdjd+TMWDSkI5AZDg8Hjsa7Wx8dbUxPdSHAx88aN/LFW4tO6OW91ZlXQ9YksNS8uYlY5ODmptT82w1BpIuVU5XHoeaNT1/StUgZJZIQTyHFvhgfXIeqL6rbygJ9vj2hQvMB7d/vVRJuXmq32p6SkMKsB3G7OaowaXqEkYDO6r6ZqO116KyUhLu15/6Ynn/x+pz4v2dLyD8Lc/8AxdLXoBp2wjsCqsrPOeme1Me4vr+6eCRpIbVAcsqZy3bPtWFP4tidwzXU5I/55wKP55qm+tx3U/FvdTM/Uzz7VP4DApcozpNYa2GlLb204lngAJIOSMc5JyTnjHX8Kxrq7kgsVuVkAMboSfYnaee3UVcgw0ASWWI5B2QWqgIPUk98e351nOTe2V/Bjai2jkErklhyMfiKEhGoUiWUveXRuWADqVckEY6ZNXNKuVl01pYlCR3EgjRe4UHk/jXNQzNqNpbwRY3SALkDFdAoSyWGBOkK/nQwQviC1ttTsoXunZY47kuSuNxAXG0Z45Ixk1JdeIotQ8Eaj5kP2aS0RcwsMFSCMDH6VHOqzaMkciq6lSzK3IOTjn86xrbSoryK5tbEyqxChoJH3gYJO1T1x35rpw1GWJnGkjCvVjQi6kjBsbhb2Ebv9Z1NVpx5VwADyckU2WCTTL8qVKAHBU8YNXLm2a88qeEbtwK4HrX1b+Dle6PH0U+ZPRno/wANvCumi1fX0LSSXiNC8ZOFQdHXHfJGfxrDuLI6Vq9zp7/8sHKqT3Xqp/LFaXwkvLhLXU7NmcRRlHA9GOQR+g/KtLx7p5hu7XUkX7yiGU4/FT/MfgK+TxcLVJI+lwk/cTMaGPuK67QrkooBPFcjbOCorc0ubawFeRUjdHtUpHZTP5kGQenpVGVpDgJj8amhfdbn6UBQUAB59KvCuyaOfGLVMjjUxxNlgxYcimEEMPlOMcYqUx+p6UKpUjbhiQcV2nBcYzoikBS30qLz3DfInFWfKHlksFL5HPSk8z5Tk5J54Gc0AzI1K2k1GLylhIK8qx6Zx39q871DRhDdHzopLVidrROeo9uxr1pXD8HgUSyL5flSQo8fYFQwH4GpaubU6jjocx4Bu5haT6c4DrB+8SRfu4J+6fQ5pPFqqdYiUfxW4OPoxro7C1tLKJ3tbWODzTltowW+tc54wPl61YyE8eVj9f8A69Y1/gN8O1KtdHMOpAK/lUHmKpxICPert0gSQqegPBqq0BcHY+D6HmvOkz2EitOMkumGX2qmJlkkKniQDj3FXJbaXd82zPqBisy+tXxn+IcgjtVRSb1JaaNUKGReM8UsaYcjFZmnXpmjBY/OvysPcVpRyZfk4olHldmF76osxoO4xV+1VFbOM1VhQyjaOSelSbJLdwCcGoZpFdTfCFdPklh2lsYx3ApNHtreHXbO5CuTvBlRR29azYL90cSMuVPynAxkV1PhqwXVdSils7uOKSIgvG//AC0TPI+tZapm0rcrbNmWRYWbemVGdxxnp7V53qOoW3iLUoIrqT7DYRA7I4F3O2fYcAmvSZMpM6svc96rCzt4juggiiIHUIFP6V7nK2j5mFRQbdjF0XSnsYysCzR2ir8izY8wn+8QOgx2rWQkKMq20dz3qRUJlLZGPrT1IckHIHbiqjHlM5zc3djOWHUc+gpWXYvY5/Q05WJIAXCr2I60KrZPcdaZBXd2EDPu27BuP0FcFrNwyafqE5PKwSN+O012muz/AGfTyAPnkbb9e9cH4iIj8N3wJ+8gT82Aramjiru8kjg9PS3uNNjifImU4DL1xnv60+7sZbBfNSYOvYocEVHpeyOLOeferdyWa2YDnPNdyk09BOKa1MqO+mubqON5ZGBOSCe1dRpl5ZWF6t1dQNM/mqqgEj5f4j/KuW0mINeTORwox9MmtlowybkbeBweP8+1dNNtxuclRJOx1t34ivNJ1AxTQ291bvh4pAmwsh6crj6VNJrmiakoWe0bLDq2HwfxGf1rM0x11jRDYSYNxBloSevutYkkElvKcgjB6Vtd7mNuh2Eem+Fp0BE4jYc4G9D/ADYfpW59niurVIrSdJYTGUwJF5I9jt5rzZJsNkcGn+bJFNlJXA68HvQpWDlubB8Caqt8XkKujHPCN0/AEfrXQQeHTE0aOUVFXJy4BJ9MGuYTXr63CC3ncY68960V8V6iLfdNeSYA6A04tITTNyaG9ksHjSxdypwqq6nd+Rrk7mS7iuTBfW0ts452yKVOPb1qf/hNNWnnxEkTluArRhv51uPPJdaLOmtxWsLgAwCJcEP2yOnPt+NXfmElYo6hOv8AZhRyAGSOMfVsf0o1Pxa/ib4j6N4mgEMMVnDBZ3EUbElEcspbBH3csB+XrVDVI4L2+SJtVt7VIZAXjKOz52gDtj9ag17XLeXwjd2+mqYhBHEpl2BGl2uoBOPoO9ctaCnF3OilJwaset3VrFd2k0Ey8SIUOOnIxXiRt3gleFxh4mKMPcHFe0eH719T8P2F8MZuYEkJxwCRz+ua898caYbDxQ8yqBFeDzRjpu6MPz5/GvAmj3ab1MfTtRuLKcFM4B5Geteq+HtWjvbZSo5I6HrXla2wkAPQ+orq/DFw1rKqMxx6muOqk0ejSk0ztdb0xLvSZI5YvNCnzFUdcj/62a5GXQhOwW2tmiHq7YFegCQXFkcdcVksuEwwPPPzGrwc3ZxOfHQTkpHLf8IjdsN6CIAd3esyfRpo7kQTTRLk9j1rvhJG21SRjGelNeO3LFnjjPHXAzmu7mZ5/Ijh5/DckUYYzcYycITWdPYtAW+YkdOUIzXpKmMHCkEN2pGhickuqsxHOR0pqb6hyI8sKBD0wD7UhwWGB/8AWr0ttHsJC2YEPvisy48J2ssjBJXBI4UCnzolwZxy4AwOlSrFuOaJIhHdyxZyI3K59cHFXIEAA4rhnq2enTVooq+SI1Jxmo9LKtdzzt0jU4/z9SKt3zeXEcde31qTTrVbW0d3XLEhQPU9T+uK3w8feuxTeqj3KcNt+6ww2ooLt9T/AJArn7qcWySKR/q2z+HT+tdHe3e1jbRjeVOWI7t/gK53UdMln1K0uZSECNkqp7f1NenTf2V1LrpqKn2NBMJYpBLGssMqhJIm6HHI+hHY9qr6hFJeSWstk4Jg3K0ch2vgnPB6H9PpVpxujz/dfP51AhARlPVCfyrvSsrHnyd9R4k8tpPNUqchSCMYwP8A69d/oXh68stOs9YN3DFEFBZWxja3TJyMfyzXnSSq8QLkksxIH44rrPDvjGDS9QlivbcTaXcgrIp+YqD1GPQ9cevNU2OJueIdCnu9OD4yEk3LKq7wFPYlSe9YT+DtWchVTccZ/wBVJ0/75ro9T8L3FvbHUvDVy9zZSLuMOcuFPt/EMfjXJwarqunSAwXE8W3jbk4Htine6G7bnSeGtG1TS2ntruAvaXC7WxHJlT6gba546Prul6rILEyRSOSqshZCV/LNaMPj7WUXb9pORVg/ETU5Yws2DKOFkBxU+QzY0TQL5dPjE8Un2jdmTajtnn121Nq+jTpZXEUkcscTMpR2j4U56Hms+x8X+I72YW0YZpDwDtNdXa6dqV1Zt/bEm/dg+X2/GnzNF3MnT9GutOEk9xtMLKRhTkgkHH4V5/p1rdX/AId1GW6sWhg0oMsM7Ar/AMteIxn7ww5+mB64r0jWtahi0TUraGZN8Vu/QncjAcCuTFzcaj4QuZpm+RoyNu5m6MOSWJOcj1rCuuem7lQbUjj/AClZs4p+tEtc2yFsmOBRj6kn+tTxxjOKg1iFzqDsY2C8Kpx1AAFeBR+IMU7RsUPSpBIh4aNfypFTIp3lAqSSuAOmea7TzRyLZMP3qOo9VOac0NiFOyXcvQB1xVfbkZwajeMkfL60rFcxbgNgjhZI8L35ND2VpcDdFMic4AZqp+Xj+8KU7iBgjHTGKVg5jQbwpcGMSLcWzAruAEoziseWyaOQqSuRxxzVlUzyU3f7tHmIp6NgdqEgbuUGtX9CfcUW+m3U8u2OBpiewXNX98bj5cqe+aPnQ8PyO60wRTm066tWxPavF7EYqu0ZU5BII6VqxW73UwBmAz/ffA/Wo7q0MEm1uR2Iwc/lSQFKTUNQa3MJu52Q9UZyRiqqySA4IAFXygJxjigxAHAUY+lOwNlbyyApKDnkGirQhBH3c9uKKAPXIbq4ZFD2W09CDICKmkaOKISSxMT0wDk/lUUcs5kOyNY8dGL09IkAJfAY8luua5jpFW8hdQVhkLY+6RyKDecYEDNgdKcSQu0Etn1pUkZWXOCFPQDrQIjEzynesUgxydygCpGuGYglHwBwewp5J8sPtG1zxznFIF5YF2GRwBigYz94wB52nt2qKazimT98oK8EY4qwAGAGCcegpwjDrsBJJ4oEVk02zUbvJj49smp4xHFuMYC59qfFEY0IcMP1qGW4jUjktk4Hy0ASszMxI2knrjpS72H/ACz5xwahMm5iUwqDH8NOLruHQnH0oAnSTufTPHP50qyFm5Y8DPpVObLj5JSjHjgdKk8x3X92Cr9Nzc5x7UwOV8TRbdakbBHmKrcj2x/SuDmjJ1i4dednJ5x6V6L4oRvtEUjtuZkIJ+h/+vXmeuR51bB6MQaiC95oqtrBGRZl4ZXJH7uQkj25rRChl3A801IVZGj9CSKRd0Z2mtzjJwiSxDYoDjr71GRgjjketORiGyKfIAV3UgFR4sLujGe9DvsXtx6DrVdjg59KZvLtg0xiMjzP1OKc5d3W1tUzKeC3pT8lEwOprX020WyCyOP3j8mi4jS02yGnae1kuZrq4XLMe3GevoKZbNJJcTRIAsR3K7P0UcjrWhYxokk1zJJhpF2Jz90HrWbBbTXlwy7mS1Rgzt03DHQVmMg8MzWUVr9olEj3KLtXP3VFXUmaVJbhujD5ay4gqXM1nAFRRK3U/wAOeB+Va84KxInAJwMChgWLh1W0SMg7WUKQDg+tcjZ6ldadqTTkOhd9wz1HpXS3VyiSRGVgA7BFHqO9XL+DTbmHbeW5j3fclXtX0GTYdyUqvY8XNMTGDjSkrpnM+J5l1aVb9UCtKoL47t0J/GsXTb9rK4CtyueldBPaC2iNsWDxnlGFYN5YlW3AdK9itBp8yOPDzjKPs3se1eGtS0a+tp5tGiENxO4kuoiOd2MZHt1/E1palaLqelS2dy2GnXajH+EjkH8DivH/AATrh0XxBDI5/cS/uZgf7p7/AIHB/Cva9m90BySDx3r5nMafLU511PoMDUvDkfQ8ut/MhleCVdkkTFGU9iODWraTGOQGp/F+nfZdSXUYh+6nOyQ46OOh/EfyrPhfcAa8WrHqe7RndHcabMJI8eoqyyOSMcY5zmsXQZWYgGuiBUDnr71lh9JtF4rWCZCInf5QSrYzx0NRvbgjhuvORzj6VOzRMNwY/QdKRXVSUXJ3dye1dh5xEtujBmycKOCeCakWFdnzDHpx2qYBc7eCccCgbNpLcDt6570DKzLGrkZJ9qSR1WIhQcHHepSPmyoGCeM1KiRs21yMHr3INAECqSqEOMAcjFcp45Q+dYuBxtYZ/EV2W1lkwEHl4wSOua5nxzGTBZ5yDl/6VjX+BnVhP4qOTmO+KOTrkYNQGINhhxVhebZl9DmolADbc/hXmtHtoj8sEfMarzwAqRnI96v+QQMk7RVaY5UgZI/nUlnMLtstW2Zwk3f3rWRs8A1VfS/7R12xtCSvnzomR1AJqaNJLe8ltpgVkicowPqDiuma5oqRzp2k4l2KVonDAn8K6G3SHVLT5W/eL95c4/Guc256VYsblrK5WTJ29GArllqbwdnZmxFFKkvkOPkHGD2rr/C2mCKaO7tpFkUOFniA+ZRngj8ay9GsZNfnItisu1dzZ4P0+tdXpMtj/aJhhsWsrqNSGDNnfxjH9ayvdpGs9IuwhO5iBt/GkUlcj04pZF+8Cfyot9ssjbnCYHc9T6V9Ctj5J7jXQbMqyfToabH/AKwKck9RVkJGBneM9h61GYkModo1znOfSgCMjEhMj5C5AFKsnGwDnoM8VIyrjoAc9TSZQKS2OBknPagDmfEExN2IzkGNeQexNcR4yl8nwzMTxvkQfrn+ldPfyGe9kkP/AC0bP0HauR8fZHh2MDOGnUH8mrpgrWPMb5p3OS09QIAfarEzExH0xTbFQbRenSpLlSsDHviulG17lPSFKrM5x+8Y/pWjaP5Y55DVUs4caeD/ABAZ+uasqu2IbeqV1xTSRxy1bLFtcNY34liJGDmuinhh1SH7RGAJCPmHvXMuBJGJF/Gren3z27Aq3A6g1rF23M2hk1v5chFMHpmrl/KkziRe9UmPPFJgTK21CCPpRb27Xkwj+bb7UtrGJnCu2F7mtX7Rb2MeUAJ9aaXcLl6GOy0G0M+A0xHBPY1U0/UJ79p2kQlGIAYkjByOPesZ559VuwpJ254FdDaNEgjtoh8kTDvjLe9Ve/oK1jmdTf7Jr/2zbHOomLMjchgDjB/AVvjTtNvSbSQSQWVysaHB+ZBvB61gw2z6hG7hd6rLjP1JNb08MiWKsOfLK7vbrWNXSDZpH4keoaZp0OiaZBp9rv8As9uuyMO25uvc/jWJ44sRe+HvPCFZbNw+D/dPB/ofwrY0u4OoaRbXDHDSRgkjuehP5ip7qyS8tJYJ9wDoUJ+vFeCz2ovqeTWhBxW7p+BMpNYSQva3clvJw8TlD9QcVrWrkbT3rlmjvpM9K0uUSWoHtVWdJFlII4B447VBoV3vjFXroFpOOQKxw2lRo0xesEyvvjBI2Yx/FjrSssewlVLnH8NLt5AzkDr2yKH3SJ0CqOhPb6V6J5ZE2zaPlwSOeKXGPl6nryD0qURMyEjGDxSHplfu+vekMjXcJch9o56dqdHtWfLsXI/CljjErDDnnp70yciOCVmyNqsSQOOlAHm6nfcO/wDeYn8zWlHwtZVnkgE1psdkWa5d2egthbCz/tjXobVs+UoMkhHHA/8Ar4qTxCkWjyfZrXdhORuOTvb/AAFbvgvTilnNqLgZuW2rn+4v+Jz+VczqUn9o6vNM5yN5wK7KK0Jp+9Uv2KVjAoUyzcIvLH1qC9a5uENzIvlwg4RcfrW0sEQiUzNtRedvrWbqk0t6pjhXESc/lXZD3Wjoq+9FoopIDGynuM1UvDJEjSLGWTbkkCnRvUlydlsE3ffYLgemef0r0U7nklV4mEccbjaV2g1oafEj6dqDPZLcSRjdvGRsUKTnj3HeoJPmkGTlQc59qvadL5NhfKjNumRkAHRgEJIPtUy0Q0avg3xi+hbYy04gY52htwH0HNehSeIfC2uxbruOAuf4iu1vzwK8V8oCMXEBG08snoauWly5GI5GB7rk/pTTC56VP4e8LXfzQXDxn1Ugj/0Kq0HhzQbK582W+huU7RzhkH/jua4k3l4ZMtcSc/7Rpftt00u1pnAxjhj+dXcd0euxeI9MtowkcukKFGF/fuCP/HKqan4thntjGupaXF/tK0rkfQACvLBPcMozI+R6saQlyQoO5z70tA5kzrNW1+Obw5qMNtNJd4iPmSGMRoNxA4XqTyOSay9Nvj/whM8BJy0mPwLA1cvbGPSPBU9u2GuLtkaQ98Bhx9Kzxbra+F4lHJklBP5E/wCFY13y05PyNYayRTT5Tu/ujNUWvrq4T97K8gPOD2rWtbGW8glCIzAYB2+9SL4X1EMDAARnODXi0bJXIxLcpWRhcZwRjFDH5NuciujFnqtmu19Njc45YLms67t5N2ZLU5HU7SOa3ucfKZQQnjB5qTyo8jdvA6EjtVlUjQ5aFgw9DTJXiaMDDJ+NPcWxUbBckNx2Ld6lWDzMbSD+NK8auTu+b8KVrRQD5MoOPU4oAF06RyAjqSewbrUNxaPExRxhh26kUNE6ctnb61fsLaK6Yr56xkn+I9aV7AkZItWC5wetSJY3EoJiiZgOuBXeW3hYfZRuAnI6bZOtRS6VbWRIlsLpWPQp82KnnNPZnEPY3MQ3SQSKo6sVOKi2g8c/hXcynSnXyY9RvLYkfOrg/lzWBeaRDES8d+ko9RTUricWjAeEnoDQkTkH5WzV0AxAAXG5c5Knip4L2CFsvAsg7/ORmmTZGYFkQZIOB3orTe+sCp2w+WPTcSKKdwPTPs5YElgxHUjg1CIBtxn5u2T1oRRIxJzuPTjrUyMA2Sm7HGR6+1cx0kQQEjLbR0OQc1J5arFuALenvSEttweVHYcnNODcYABx2NAA+FARsqR1UdDUwhyoIIBHPNRuxd8gJkAZwelNDMccqFHfNJAShQqFd5H0FKVBUAD5hycnFVpJlJG1cejZ61CZz/EwIPv0p2AuNkgYIz0GOtJK+xlLRg8cCqvmblLR7WPscUgOJMsAeMDHamIskZHGxc9vT8argPu6855FKuWkGDgDtjin+X82AwHpj0pWAmjgUuN0gX26U8jah5HHbvTY2QOSTnHUDpSGcSPtAxt46AZFMRg+Ko8QWzg5ALL0+hrzvW4wzrJj5lOM16j4khLaagbHEgxj6GvPNatjHbs7dAQf1qNpG/LzU2c6jjefWllYHnvVaRtkrEetKJQ3UVscFiZWpzPgYqAN2pSfWi4CscjrTU+9SdaUHFMC5bNAj+dK4yvRe5NStqTSTBgOM1mBcnNSK2SFHU8UgsdnZ6e2obZMlYMDcc4/AVBeS+TcvZo7bEfCovRueB/KqMFrc6baJdPdLuY/JAmWZvwFLBqMMd291cRu0gztiC5bOACePxqAOit9G0hrmSS6kmS7Cq5deUbI9PqCKyby4X7U2D8qZA7U1NQmvEeR7d7UqpVVYENxggnP1Nc3qF47sYVOefmNa0aUqsuVETmoK7Osg0KDV0We4nKOwHkAHhV9T7n+WK0LS0e0R9P1JfMhkHySDnBqjB8+n27xEAxoFIB6ECrVvrmCIrkbh6kV93hqMKNNRifEV69StOTkYOpQSWd4bZ23on3G9QapyIGBHWt7xGqSpbzxtuyCM1hElRz0pT0djelLmimZ5h8q5z/D1r23wfq76r4Ys5jkyoDE5HfacZ/LFeOSYdCB1r1rwJB9k8F2Y5PmFpOPUmvDzKCdK66Hu5fUftLM19W04alo89sx+eVfkB7MOQfzrze0cglHBDKdpB7H0r08TKGCPu9AR61wviiw+w679oQfuLvLcdnH3h/I/jXzM1dH0tKVmX9CuNlwF9a62TKkEAHI4ycVw2kSBLuMnpmvQLhohZQu3IbjpXJFWqI7avvUilISc7gET+8TnFKpGCu4Mc8Y/nSM4z8o5U56kipNjSx+cQwKg4Cjr749K7jzCQlFUySNj+EHbUDMSnmRjfjkqO3vUbSlHI2kkDgD1pI5ZN+1YAoPJ54osBOh3AHJz6AcYp+fmXYNxz0A5NRzieWH92QuTww5H0pBNKrDPlqQdmBk9uvtSAsF9qlmIG09/wCVct40lDrZhMdX/pW8iGNnk8yRi/RMcE1heLY5StrLsBjAbkDoSe9ZVvgZ1YT+KjlUyJSo5A6moZlVGzu3Oe1PneRRsjIQdz3NVljcP1A92Neaz29ieN1dgsv86mktwkZfjHbFQhYyww3mEegwKsRlzwSGB7Y6VDNIlbRos+MtMJXOJc/oag8cA2/juc7NiOkZ+vyjmtvQbMyeLbEggbWLnPoFOab8RdHuptWh1KOB5IWjCOyjO0g8Z9OMV2U03SOCpJKvv0MK3KuvXmpViDHDACqtqMRgHrV6EiRgjhueNwNcMj0I6lrSr680S+W5s5XjPt0Psa9Q0XXLbxVJBLPpywXkJH+kdAf/AK9cAunNYov2lisci7lc4wB610Pg3UR5UtvGxLId4OOPT86iMXN+6FZwhHmkbkkbRykEn5SR9ackQdiy4Yjrj1xTH3NyQT1JNIpYoFzjHJwf1r31sfKt6j2K5w7bPSgh/IaUElDxkdDTSkbQMwwCD3BIY1Gu5o1D7tvUAnjFMB4lRjjzAOM5A4JzUN/P5dlK3BbBVffNTYjyCgJxwNwICmsjX/MNog6J3I7H3px3M6srQdjnncM56jt0rN8Qaeuq6PPZhgCRuVj2Ycir8krRLkgM1RtzAWI2uxzg1vc81HmdpJ9lna1vFNvLHwVbinalewGIQxSBmc7Rj3rvL3SbHUhGt7brKMYz0YfQ9RXnM2k/YfEDwZJSGVsZ64HT+ldEJc7sbc1kaaL5fl/3TgH8KdJiObI+61Oi2yO/GARimupxsbqvQ139DkQ1W8typ+61NyY368GhhuUZ6io2PHWpbGWBKcYzSh/WqyvkU8NRzBYtrJtXAqOR2lbGeKiD9qmXCjjqaq4rWLMMnkR+XFjzH4ye1bdjY/2ePNlmSSTDSZUnAwP171gWrfvhgBpCcKD0FdE1ukMLQtP9ouJIm3bTxzxgVa7gzG8PRmN2dJtyOBuT3rYXVEtdTjikUNEwJdT0IJxj9KxNKCRXB2EhWHQ9ua3NZ0hkhjnAOQBmuTEzap2RpTiubU9VsrOyTw5Z3OlM32Niw+Y7mQk52n6c/hTSWB+YqgHAPrXMfDrVJHsL/S3YFDGJkDdmVhn9Ca6bJK85IHtXlM9Km/dOD8Yaa1prIu15juRksBxuHX+hqjbsNors/Elp9u0WVeTJEPMQfTr+ma4O1fFc81ZndRkddoVwVkCiukl++GweQOc9K4vSpwlwvPWu0zmFTlgSOMCuenpVR01taQ1wRFuJ59O5qNnjVfmbDk8Lt/rUx2luM/lTNqs24AdMjFdx5g0DI+dDwMjioy5K4U/XmpNwEmDnBzRjeyOWPzDrjt0oGNTCIWyT6juT7VX1SYJol2dhjcQtwenTH51acfMQcMB17VleJJfL0ObH/LQqnXJ5P/1qT2Kirs4yzTp7VZud77IY+ZJGCKPUngUlsvHStbw5afbPEkTbd0dqDK316L+p/SueKuzuk+VXOzhhS10hLWIAJDDtHvheteXqGaZivQmvUrpwtnPjqEYfpivOpkSCRuQSxP5V2w2ZnQe7I1iWRcuSRTZBvAijXag5J9acGJ4FSsVigLHqa3idaOXmi8m4dB0B4+lNnYLcQMxyBk4/DH9au3MDSbnA57VTG13Kv/d7/Wu2lPmR59WnysFObjCn5duRSjzImYAsoYYIBwDUccTfaGRWGcDGT2q6B+72uPnH61vuYlWM+RJx9xu1PZSkgljPvTGXB5HFKrccGouFjT8xZY1ccHvUbH5s1TWQoOKDMTVcyFYus/HHJNSoPJXn7561nR3G18961LG0uNQYOi5TONxPGaXMirG1qLXl34Wu7u4ClpFjVAP4VDD+dVLy783SLCHABQEnH4D+hrQvbK5XRpfMeUKWjiUbMK5LAY59Kpz6fv1MWluC4QiFfcjgn881y42fLSt3OilH3rmr4euLey0x3mk2NJJnJ9Og/rWyk1tdDdFdqWP93tVRdCgSIRsxwgxzyKmttHht5PMVMbT2PWvLikkc8m3Jsp3v9pIGKfPjpyc4rl725vt7LL0J6cj8a9DUkAcfMPUdfrUVxbphXktlbqRxVqSRm43PNhdzpJkY2njNRSJNcEsBnIxg9/pXoSadZSEboUAUZwVwD9aSbRba5XCfugOhC8Cr50RyHArpN+kaM9rNsI4IGQatnTIzHndMjgdGj4ron8P3kbDytSaNMcB89aGg1hR5LXQlQ+oHWlzByHJNY4l2rJyfVTQ9q0Lbdu/H8S5xXStpF4s5aUKQBywH+FRy6DL5SSxzghs5CMcr9aOYOQzrG9vIeRdvEvTlq2rXWLiI5kv2fsMgY/OqSaTdbh5oWVT0zwTSSeH7ZoQ5nkhYDkHgA0tCkmjoRqenTEedJAXA4ZgMfrUUtnokyrlrdgwztAA/UVyE+gYYiK8SftgNz+VOi0C9JXyndW9ONtHKu4+Z9jfufDGg3AIjuUifH8L9PwNZVx4MjUh7W6SdW6AEZ/GrVvpmr25Ikt4Lgd9xwa1LbTyhEj2bw7u6EMKV2uoWT6HLy6EsWVZ0GByMUV2nk27QMjIQSMDcuKKOdhyITzB5gUEHHOWPB9qU3LvJjy2A/SqsTCEhQdzE8Mw5/KrDPIYxk7FPcHipsMPPdZGOxVQDhgep9qaDIPmKhx6lulIG81iysGcnBYDGB+PFSSM0saMseVXg8befXNAA4RArg8tnHrSqBt+b5jnjNKp3REbdo6evNMcgqS3De3emMnAQIEXr1OO9QmLexJIJXkU9WTO5QOB0zxT3ZWiHbrnApAOWJdi4K89gMGmLC6yyMwGM46UiSxNvBXDjHRsZHpUuVlkJ27WPYc9uBxSuApTGQQCGHXNNKoz5IHqBSCcqoCjBJweRilUbiQxC57YyKYD0RNuNoUNyc8075VQKAq5HGKCU6kckYA6UOQyDHU+mKAMbXpz+6hY5VQXP8q8+12+DbkxweMV1Hii6FvdzHJ+UAfpXmt/fPczkjO31xU7nVF8sbE0Omtdq5ikUMo5Vu/41Xa2njBJgbA4yBkU6znuIT5kZB9Qe9dPbDEDlhgrwcdz3rqwlH29TkbODGSVGn7RI5HeR1UijzAe5/KtS7UhsVkzxnqK9CplzjtI8unjVPdD/ADFHegyJ61RKSZPzH86biUfxN+dczwcu50qvEvmRR0J/Kk8z6/lVINJ0LNUi7z1Y/nQsJLuDrxLiaje2+4W88ke5dp2ntRaard2QBil8uQDaG3cgVU8lj1JP40q2+Wz3rSOBb3ZDxK6F6XU767ZDLcu4Uk89yepPr0qzYWy3FwFkztHJI61UgjwMGt3SVMO5zEHDccivZweGhT0R5OLxEmmy/ZLHBLtV22njGKtXNjHNGXjYrIPUEVWkjBbfADjrg9RV21kkmXHQj1Ne0krcp8/Nu/OjGuJp0j8iXoDkVUbDCr2srJHcDd0I4qiBla5ZXvY7qa91MqSN5b+1eo/D7VPtXhya0ZvmgbIB7A8j+teYzKD71seCNQuh4pt9NsEMplffdEchIlBzn8SP0rzcS4xhLm6np4aMpTi47o9gjPII+Yr2PeuY8dXKRaTaRZ/ePPuUegCkE/qK6nymwNoLE8cDqf8AGvM/FV3JL4waKX7lrtiAPbIyf1NfLI+pjqy5pvmSBCqsW7cV3EZu3tIvtCYVQQB6+9R+GdGtpbeOaAAPjk10esWYj0tSi8gjNcbdppnoSj7jRgqCXCBcEnPT+tKzuJQSSCBgHPamZLN+8ydvHTgD0qxuj5j4IJwDyCRXXc84adpUbnDZOQufmJxTY0B3N8qgDo5PFMkzu/dMAcY+ZeKkRC6/MrK46kD5c0AOZWUOp+QnoVbbio4yNykMHUjhj3pJohKPnPAGcr1zUkaskYUMqnHHc0gAy/PsCcnr2/WpJAAu0mNlYZKH5gfxqMIGwDIy9ycgDIqaKJZZP3KGRmBxjvQwWhiXHhbTrqcOpliyMt5Yyv5dq47W7UabrUtlBmVECsGbgnIB6V6Y0mIzk7ecg4wWFefeJHDeJp2IB+VBx/uisZ0o2vY66WIqXtcz0ilYA4UZH1rRtLePAZyST26Cq8TgKR0pbef5iPQ+tZKnFdDq9tN9TV07bD4msmQYzvX81Ndg5yvyOxUDnPHNch4eDXXiNWwCIImY/jx/WuxMZIDFMqehHeumGxwVneR4v4xmn0rxPexxgBTJvVcdiM/1rGh1zVJWAiijQ/3iCf0rp/F8S6n4vuhAN4QrEMc5IAB/Wt3wj8Pxf3e26k2BAGZVGT9PasZqnHVo66UqrWjOes/7Y1RIvt10XghGEQ8KPwFeheHtKutNt/tMoVWnXCJ0OB3NdhYeCtI0pVeOAu68gyNuwfp0qjrDE3gTgELwfTms6c7zUYqw6y9xyk7spAyhsbic9D2p0LAYBOeckentUH20RzbFJL9+DgVIHEjYLfKB3X7vsBXceYXJW8q3ICqA3Od3X2qESK6HbtGB1zn/ADzUDyOsZynCnJDURt5jZdgm3qTwP8KQyfzS0RQ5IU5JzUTAOhVVBXGCCO1Sc+U43b5M/cHP40yNcrgbjz9RQKxi6j4cE2ZbRwrA/wCpJ4P0Pasae3eIbJ0KsOxrt8jdgkB8cjoePauHur2bWdf1GWFyYLaQWqL/AAnaBuP/AH0x/Kri2c9SinrEYyfu8/lXHeKbGRL83sS58xQG+ortmKlmjyNycEelZWoQedGU4x71tGXK7o5fJnAW975ZIYYapZbl5WyOK059MhMpWeLKnow7Vmy6c0KsYpGO1sFTz+NdEa62YcqIzKcYJqPcSaapZnKjBYdiMGnZKnBUgitPaJ9Q5Rw4p4fFR7l9x9RShkPG4Z+tHMFh2+tTTNKe/tmnE4jAYpgqTnisk49RVy01W5soPKiEZQMWG5M8mjmfQEl1Or0bw4pkVBdqsrnG7yScD8SKz7aVo7wujhipH44JP9Kz4PFd9byAgQgHgkR8j9aqoJ7/AFe3sNMcyyzERg4xyetaQqNK7JlGPQ6mHSkm1mKaAZhkPmlR2Xr/ADrqiUmhaGZeGrSn0dfDWhwW9v8AvllCrMZFw5cD7wPp6DtWU0qsfu4riqVfaMajYd4Y0s2urXc4JCRREZHcscAfzP4V1e8bRgE8YHrVTRgh8PO4UB2uTuOOoCjH8zVkYZRjac8H/wDVXK9zvpr3QlwSwBDDGDmvNdRtPsGrz2w4VWyv+6eR+lel4VXYNwMelch4zs9k1teqvDAxse2RyP0zWU9TppuzM6ybEyE+tehQqX06NwM15vavgg16PpbefoYI5IANcb0mmeh8VOSInYyDaQGzwdx4A9qeq4+YhQAMgDgimY69ueKnWSNFY4X7oHzDPPfmu88kjdf3IlKhieBg5wPem7U27z0JwSB+tSbdz5YFgRwRR5RGByVwdpGOfwoKGBd+CrfKOnPU1keLIP8AiRGQgfu5UJ/PH9a3I0A27VHfqcA//XrD8VSH+y44ST+/mHH0yf8AClJaFQfvHMKoWLcO4rd8DSgw6hIrbZTMqg+wGR/M1XstLE8RyyhVGSDUWi38dn4mjsoVCLNmNipxlsZX+RH41lDRnZVjeFzpdWn8q3CswO/5Vx9eTXAkb5WbfvAJGfxr0PULI3tg0SBEkGSjnt7E+lecWl5bTDbb3Ech6MoPOfpXXHVEUZRtbqXYxjnFI43n5vyqXYnHGD7Gjy/RuPetEzvUSm8fHArD1GwYymWFyj9x2NdK8ZI6iqU8JOTtqlJx1RlOnzKzOVLSxygvGQQMZXkf4043Dl8/MfzrXktSSflNQNan/nmfxNa+3ZzPDsp/aN3B3D6ipFkH94USW04+5GB+NQPFdrxtT8RQqxLoSLQfNIzY71SMVyT9yI/8BNW7XSpJmBZV59Aar2qEqE2GeM1oWOvTWUCW6FAu7O4DLcnnHNaml6Ha5Hm2yOO+a9S+H3hu1smm1L7Db7ThIz5SlgQeSPSj2hTw0krs5vwzpup+K9Wt7WeK7ttH8wSma6GHlCnIVBgAZ9u3c1T0idIfGDKoyFunC5/3jXtjPHJKrMH3RsHHTg14Pf2jaT8Rb+2QnMV2xUH0Lbh+hrjxcnOKNKa5W0ddJJsdsc4J7UyGYu7FAFHbP+etR3G7zCynqeR71DtUSIWO0+uQBWJwltiVIGcYPWkSQkAF+uRyDxVUSMh2+XuyetOjm2As3J64PT86QDt2MhSuR/F3NPRyg5J9B2pktyHt4wsUYdGJLndlvbrinrPG23zGAJGTg45+tFxA8gAGGO7sD1pQryAcjaODjqfpTHcsuxgpB7lc/l6U2GKOCUo/zbupB/lmi4Ej/MGC5GeOR2qAjawA3Fc5OelT+Y+FdAV9Axzn8KikuDIEH3Oeh6UxDgFI3vxjjIHWibDRDKKUx1Zc4+tMLqYkAk/i+6ei/WnGeTaw3kK2B8rYUjPpQMptY2Urs/2dN2BkquB+FSpDFCwCxgbelJIygZAIZjnnjFNIOFySC3oP0pgPeUiUMwLgde2aVtQ81tqL8x/izgD8Kcm6KLBX5i2fm7fWm+UWcugQjpjHNIRKuNuCNzEDPt60URgHK9S3ULxj1oplFQsYzkEEnA3Yzj1pYygcsBnjuM1BB+/ZQwwrHA2n3omG1zGpyASM/wD6qZI95YIyGH3zkZ7UB4ztUDnrk5waREzhVTeewFIZJm3gAAEfd60WAsKFQN5zhXByUGaZgu7kk7OuPQf1qJXkbBPJPBzUhVVUblZj1Pp9KLASR7PMUEnnqB1FOYFTsMZIPO40wZYtgAE8nA5/OlZJI1UONm4bl4yaQDkYIxLLuHoeR9KergLvTCt2K9qgDqzMA3ydeDk0iSph8oxKjIyMZosMlVwTsznB54xQlxGGZRGZW6Bc9Py61DGjYZ9hjDdC55PrjtVhAMBgpC9OcGgCNTKZNzMwUcYJ5q0EYw7igVemQc5qDZv+YAKo68Z//VUmY1jcsCinkEcDPbNJiOE8Zy+VNcuknz5HykZB4rz6Z5jCsrRqA5x1r2HxBoz3FslzFGSJvkdRgscdwK861HQY7a7FofMd34AfIK0I6V7y0MaNHS6hVn3qT9xeAa6+VwUAQbQ3OKyY9NW3YWsiqrHDLIOcVUvdYuNM1FLY+XOhQnIPfPGPyrvwNWNKpeRxZhRlUo2RPeqRJ61QlTNQy+JIJGy9tIp9mBqNtatG7Sj6rXuvE0ZfaPnI4erH7IrRc5xTPKb+6Kb/AGxaf9NP++aT+17X/b/75/8Ar1m6tLubqFX+Uk8rnlKUID/CfzqMatZnqX/75/8Ar08anZE/6wj6qaSqUn1BwqdiRUPpUix5NRpfWjH/AI+E/HiplubVjgXEX/fQrWMoPqYyU+zJooXeRVVSSxwK6GHT7lY1ClYtowcyqv8AWsOze387c1zAoXn5nHNaUV/pabxNf26kcj5siuylOEdW0cNaM5aJP7jQj04k5fUYEPtJuz+VOSC1t33edcT4PRBsB/E5P6ViyeItHt3ytz5uO0cZ59ucVWm8dxRhvstgX3DH71sD8h/jTljKEN5GccHiJ7R/Q19TkWV1ZIhH25JY/mayLm8t7RczzKp9Op/KsK+8Rajf8PIsS/3Yl2/r1rKOWOWJJPc15tbMU/4a+89WjlzS/eP7jVv9dacGO2BjTux6n/Cup+Ek8yeJJY4+FmhfeR1wuCOfr/OvP2GOa6rwHrjaHr63hJEO3ZMB3Rjg/wCP4V5FWpKrdyZ61KnGlZRPfIm2OAScelee+OrZYPEssgJ/0mJJTnseV/8AZa9GOPLGdsiHBBJzkAVwHj5j/a8JVFA+ygAf8CavOZ6VPWRq+A9akASEvnP869LuCbnS33c8V4po0b6d4X03VYRmZrx4io6MnJB/Ag/nXqB154fDbTOmWKgAD1NclVNPQ9Gm1JFWSQDg53rxn2qOZi0gzgtjOAe3SnqSxXcev3iTxzSKmWR9oPOPmXiutLQ8qWr0HQkOAgdvlHcdqmG5Y2AbAB5y2M1FnGVJI4LEZORT4y08fRCM4GRnHvQA2RWZNuwIeuOhFOCybS4OQOPwpEl2SEM2WHXJyKfKEkYYyc8AbsfTmmA0tgAqVLd+MDHvS7syCQfKd2Rjjn2NQycJlsY6Hnv7+9EEucBQMg5zjkUMSJ5XILE53Dkg849q841SXz/EF446CTA/Dj+lejSsoYl9oXGevFeXxuZbl5Ccl3Lfmazkb0ldmtbKCvQdKjmhSLc20Z9aktqZqTbLZyPSsjq6G54Mt2SynvyObiTYvODtX0/En8q1tWvv7O0u5u8kCFC2OvPYfniodFhW18P6eoZmJiBIx91jz/Ws3xtN5ejQwY4lmXqOoGT/ADFb7I4n70jG8J6Y8k6yOC9xMc5POM9TXtHh7SYbK3CxoBnlm7sfWuI8D2AW2Wdxl5OnsK9KgHk22cV59+ebbPUfuQSRBfyBIzjtXB3s5n1GXA3YO2uo1u+EEDs3YVxiZkXzGU/NySeRk1pQ96bZhiXy00iXywpGBjjkVHNujYFkTDchm/WnsrgfKAFBzz8xH6e1SRXMc0QilKsOMbuoP1rvPOHvdR+Y0YVssOUQEjB9T6UwxQR2sbAkuBkgpxj2IPNRMrea2zJwcHHXAp6hm+XLkjnOKLCYCYsFCjbxk4+lS4IkU5XGc4z04qNW3YyhAB6g8YzTwmSCR90/KeT+FFhpjL6Yw2FzPtyYY3k+mFJrhfA0bHw5FK5y9xNJIx/4Fj+ldtcos9pcQjBSRGQAHuQRXJ+Frd7TRLSJ1KkGQ4P++auOxMtzRe0QyzSEck4zWQ+nXSR5J87nk4wR/jXRHkH3qIoNuFOPbrTuQ4KW5x11bEPh1IPvWbNagsWHGfSu5ngEoxJGrisi80dXH7oFD6HkVJk6TWxx1zYD721W9xwaryWaXMYV/ldehIwa6ZtMuVT5ozx6VWNrtPKkH0oM2mtzm0tJLd9r/Mp79asHT45hkDBrZezEgxjH0qNdOdOUk/Aijml0YXMN9LKtjBx7VYg0KSZfluCh9CM1tJC/Rkz9DV2CFQAQpBFUqk+4nYw4PBzXLhWvyMnHCn/GvXvBPhDw/wCGj5tsyXd8U2tNOfnGeoVegH61y2mWn2m/iAYxcZLbc4PauiTTby3nBYyS55VoVP68USqSYjodfgsV0tyoVH3KV9c5rjplWuk1WRrjSZDPbrBNGowzuNzcj+Ec5rmRgHLHp61KKR1NiiweGrW3aM+dIftCkjqG4/kq0ihF2rI2ZFPpwwz0qxOYZIo4pJGQ21ukaHOASAM/nmqkrBAMkMHGRg/5xUvc7I6Kw7rlgyhQcAc1k+KIhN4cndgMxFWXjnrj+RNaqyOixu6q+7BwrZwOnesLxZqObIWq4DXJyVAxgA/1OOlS9jSO5yNm5avRfCU4fS5kfkAEV59p1nK8wVUc5PQDNd9oGmTQW0zMWHyklSMYrjmj0oXsy2hDNgZyTxk9fagBAUcoduectxmjcmwknn3ocOsRYAiP3GM/413I8ofJ90JkNtOAe47014m4OSpPC+9N83KkfLgHOFHWnIVcBSCCpIyemfc0AAjgK5cY9ME/l9a5zxLJ/wATa1tlkDiNC+B2JOOfwFdIDsAGd2fQfrXH60HXxW5bO2aNGQ5zwBjH5g1Enoa0leQ68vVtNPaQttwtczpbSy6zZSDJka5Q8f7wrUFsNc8V2mlzMy2uGkl2HBIA4H54rL8NTY16zA3Flugg4/2sVC3udstmj0bXLua18OX8tuTujt3xjscHn9a+eLqPy3AQlWXkEHkV9Ga1cRwaHfuxDf6O4BPUHaR/Wvnefb5zkc5NelhvhZ4WIdmrGhB4i1W3bYt2zKOAJAHH681oxeNb9MCW1gkHtlax/swZsqVZiASB2FNFuw71tyRY1ia0NFI6aPxuh4lsCP8Ackz/ADFSHxhYOPmt7lT9FP8AWuX8kEetAiz0Gc0vZxNVmFddTp18T2L42wXBz6Bf8ahl8UWuMpaTN9SBXPiExsHIIwMgg4zjmlWEqoDDBAoVKNxvMK1jUPijeTiwPHcyf/WqBvEEshP+hoqqASd5PWqYhJPyADAz1qIk+YyjBO1R69hVeyjcz+vVrXuWpdfnz8lrGMdRk1pp4lmtXKrawsP4cuRn8Kx44UXJwHY9fahZMoueWwuQR7DvVezgRHG4judTZ+OrlW+bSk49JSP6V3ml/Gg2OnxW6eHHcxLgsLoYPqfu15HEoyOOO5Nb2gos2oRwOiujHkHgY71p7GDJlmGItqz1/Q/ifd63d7V0WC0jcYV5bknnsMBa583Vz4i8Wza7LaJZ9Mqpzu2jbxnk9Kdp8NvZPHIEWQ9ixwB6D2Fbl0AZN0ka8Erz3+lcuMpKCVjfC4udS6luVd5Mqt94E9OnFLhPLLMhLMOO2PwpZIB5i7kILU99wGxCDgZz1/TtXnnQMVY1iUvkZ5xntSMqR7sKgHaomjUJvDEc4G88motyy5RMjaQGB9aAJ5FK7TgZAzjGf0qMBHlPIVQcHHINPMWSAwLEt/D6fnSF3coCNqJnGF6+1AhrNskLP0HcgYJ+lN3iV8Iv3OfXFPWIyqGZw+ei+lIY/LVRG+3uccZoGWYkxE0hI5+XBPJ71G6BiflJRuzcU0oQc+YM9MdvrSfMz43MT3JGc0AJ8yjaAAOhwev40g2ynlGB9yOKUsAygg885xn9KRgNq4bdzyB2piHBVOSV/wA+1K8KY/cAZU5X1qWLYFZixUqMgFcVVMweUApt988+1ACOJCWIO4kZ+ek81iw3ljjGMKTzj2q40v8AooaUY6/Mozn2qvJzlo2O8DgqcGkMrG7lD4WPJJySB1op7LtAaJmzt4ycAn2BopokgiAI6hDnJZjge3SgmBFISQSnocAgU2OFpW/dOoCgkh2ABHfGf5UjKYzudgh+8AR1B74pjGcjIG7A65qbzBL/AKrzGjUDOQODTI3RAcrhz3znjFNE20LGCEjyT+fXmgROpHIGQckcjkUEyYVgBwMZHU0gnLfMCS2Rgkg9KkT5yWAVCSGwM5FIaBGYKwZS3mDBB4+neokdiysHPy8cDt3qSbc7LHk4BztHf3pojdCedisecGmrAKoV5nYvGn8WSvJHpx9ae0hiZTBK7Owww2gBeenPWmRW3yOqOA2wk4GR645xSqjbQZDh8f3eh/rQMkR3lcAuWxxtxgHNGwAA7jtPAxzSrHErGTJBHAGck04BvlUYVD2Gc+4pNgDIWbG8hTzgjpT84TjIRuDuHB54xSSsI4iS5V84wVwcenvUat8oG/5uo6/lSAc0ZkLElmbqeO3vUd1ZQXqFLqFJQCCN45H0P/16eZiEcrlFY4z0z7cdaazgHDKXI5JIOaLCuYFx4MsJLoXMU00ByMrneCB9eled/EiyttK8S2sVnGscZtVY47tubJJ7mvZMhSNpXIGSR2/+vXl/xetT9r0y+wf3iPESfUHI/ma0p/ETUk3GzPPpeTu7NzUJ9KesgwUI4PT2ph4NdBzgFFBABoBz0pCeeaQARikxmgHFJnmgB+2gj0oB9qcCCaYDcUuKdikoAMUopKWgBe1JigUufamA0jirOnLLPeR20X/LRgvpnmoGq1afu5lb7rNgqfSgD6Us4ha20EEgDPGoQkDIOBjNUdc8L2/iJIpHuHtZoMqzLg71J6AH+fvV+Av5KSLg7owcsOuR1H51zPifXZLa5bTmle33IHkZSdzA9AD2HHauJ+Z3U02/dM/xXfWdna2HhjRwW8hw0hjO9lxnjI6sSSTXZRPbxaXb2Qy8jBWIbr+P+e1cNpt9p8KCPQ7CW4vmGHlYZ4/pXRaTpV5aGae/nElw2G2A5C59+5xWUlzNHVzKlFq+pusuWUYBO04AwP1pQ75R0kZWA+9nbk4qLdujzu3jGAuMbaeGz8iMrMcZHBArU4kTood2zIDIDkluajZRC4VchicNjgGiDfLKEyQ2Ouc8Y9/alUb2HmNiH+9SAcxAKKmQ4wUA5P51BlTIwSP5SegHT1p8iEzPIzAhQD97t9KYQjxghc7gTn7oIpgOgOyVZGTAGCFI9uDSriOLjAJPc0wu0ihSpBOAPp6dKI1Y/eJ+bpnjP1/KgBt7Jizl46RNg9ex715lZy/dr1CaESW7xkn95wAFwCCOteUwny5Cp6qcVlM3o7nRWzAgU3U8G2PuKrWs4A603UJ8wnmsjrex32lSmTSLJ0CIBChDE8ZwAKxvG0ZntrJPnyLlV5Oc5Bzir3hwFtAsCSp/dAbSOvXnFM1S3afVdMtAVZUkaVu/IGPy5rebtG5w043mkdX4XszHBEgHQCuuuj5MIXuBVPw/ZiOAOQOKi1q9VFfmvPXuwv3PTl707Locl4jvEmnW38wKWOST6D/OKzzFskYAY7FUyf8A9dBl+03Uk+4EOdqjHIA759zT97ICQxXPY+vqa7aEOWJ5+Inzz06DAzByVRzGPuMP1BpxgQurmFS2crjP8waRY3BYbsBegDdcn9aemJJAEwoUHBLBe9bGBDPcrCyIMk5wTzk+mTU0XmgGNnLIBvIxigKwUttG0ncrH1//AFd6mXYgZiuOuATnigVhgTYBsbDLjjHB9DmhlLODjnHZqZFtG/aCmwnJXqR9aUllXCkDJ+U4ORQAsSxxNuJQjJwpJGT3rGkiEd58oG0EnA6cnP8AWtkAF9u77/Xtn86zrgqHZugBqoiYxGBJTvUZGDxSE4cOvSl8yNJGDA7jTEhhPNRuoNTMykHGMUwpleKljKxX2qN7WKUYaMH8KnkynalRsipKepj3GmptYxHDLzg1SeBo/vLx6it5yDdBT0cYqpPFtcKR3oTZm6UWZqwHrjinrHjvj6VeCKQCvarkFukgB2g468U+YzdBdw0F7tbhltp5I3I7d66O1muLxpRd3suUONrNtx+FYgsoRyIwDU4hjQj5AfwouCoeZqX9zbrYvbwGOSR1KkoP1JFY62P2kRxN9+SRAvp1qwQNwKjFbPhhEk8QQtJjakch+ny1SNI01EJC88i+Yo3KcEk8ZA/+tTNoLFQWCgfdJ46c5zzVk4SbasxdCNu8DAJ/GmSK21Qow4wcbcZx2qSxgMaCPYrBiM7QueK4fxLITrTEHIiVVAxjHH/167bzdjZLr83DoecVwfiaX/id3OSATtPoPuiom9DairyNLwxPB9uQSjKNXq1hZxR2524ZHFeCaTfiK8MJbDA7lOa9o8Iar9vsVV2zIvBzXPJXPQvdWMkrsneMjIDEYPTg00yKVGN+AeAT0/Crt+qw6jOG4+c4/GqchJYgOGC9GFdUXdXPLmrSsSxorRtIzKGUAYJx1qNQTn5sAjJ6D8KGk8ttquWAPUcdqRIQ43AjOM5H9fSqJESJQ25iV3d+o/LtWF4nCW13p12QCpLRMCOncf1reVjE27bwucms/WobfVtOa2lUg4BRum1x0b9amWqLg+V3OUsZf7I8e297Krx2c0TJvc5VM/8A1wKn03wzqFh4uilWMTaa05uEuUYFdvJGfQ9qo3tvqOmtsvrdbqFOA6Auh9/UfjV3wxr0NnMloG/0ed9oTP3GJ7A9s9qlHW7tOUWdZ4lVJ/DupK20L9ldt4PIwCR/KvBRBt3mTr6V7d4ntETwxqW1mDtCRjPv29q8VnfLbl7ivRw+kWeLiPiRNbfcCdvpTvKYtlhtI6im2pBIJq+yrKuD+lU20yErrUz/ACj0IxinGMbMYyfWp5IZNhJLZHTFAt2ZtzMB7Ae1CmHIVhF1VSSDgY5+p/lUxj7c5qYRIo3AAHnP+fwqlfX0drEWJ5PA571aZLVxMhN/PQHmqgkR5sK2Rxkj6YrKubyW6O1CVT/0Kn280sXA2/Uik22FkjfRQqenFOS2U/O0iqAinGcnoO1Z8N3McAeU3bG7FaVuGmX96UjHThgaLtArC4w3y5PvWppcv2SVZQCZQeAelVs2luo2sJD0wp5/GrdrcBQZZExISAidvTJ+laxmZSpnoGgG4u7/AO1ElY4dvyoBlmyBnB7CukuGEt3JlQdzHp25rjfCMs8axXsylWk4TPcA8sPY8fiDXWRP5m4scMOhNZYxtqNzbBpJysIcKNu4hWOevX3pDGxPDYxyeMU7AkO05ynDA+nvQ6gDOeG715p6JEYiv+2B2bHPFIIUXg5bdznHQUuwMFx0GcZHP50qglc5IK5XOemaYCONpXjcGHy9uabInlqSC3OOKCA8JLqdyk7cZqGdpDjEufY8A+1Ah4lcOFK9+KeZf3zR5BweQKh37ChKKOQQud2R70sYHmFypz2AosFydihcE5HOM+tJuQuAnJHHHpULEM/lAjewwRgginZCIURQG5GcZ/z+FFgGllxsYk5bOenWpXQmPeHBB6A1DMhgUEhWY+h4/OpNskaHy5GRgNof0z2NACMzQKvl7WyeVzTROpZto3MOVHcevFAkYFVyhUDHzLk59/SkRCf3hjUnbtyvB9MUxEjTojgFCwB5Y8qM0k8vlsPLTCkBsP1quyKwMeJUwM4ByfxqVZEaUozhscoemDjpQMZJCCRkKxPoaKaMtJwAMDntiigRXYbHSSQhgeSXUnFMnIXEihUTsA27H4UOsjrsTdjPQN1/CmyFmRLfdvZDtG44IOemCeKAG2zREoZi5jDENhckemMnFO8xGmcIqruJKlgMj+gpJYHMjhgrHO47SPxxTFYK2QCox26/pTEXH8y2hX5ljYjBAwG+pBpis5Adfu9Fxyc1XCtLLvcnd37VZNusDhHdCSM8EHj60hh5zCRg27fj5gxxgjpTxLJIAFXLccjgVDGhIwCOD16/rVrymAiG4blByVABx160DGRttO5ep5JDdfapvJkCkudqDlumT+vSogyRANnJbqDSlssxIUZ4+nvSAmMm1sI+48jONuR9KaW3lf4R14am+SSflbJAIJHP406E8o3mbCc/MwzjtQAsYV22s4y/bB59qJY440+9kgYJHPPpmiNQZcANngYHUmiYAOV4BRuucg1IyJyAuFVeRkcf4U5lgYMYZGZQAGJTHPp708oWZ0Kg5PIUYAHr7UifMQ+ME8Yx6CqEOEUksgZVXL4BU9PWuU+KGmSal4OaRYwXsZBNle69D+hz+Fda2WOEAcsxyAMnPemz2i3FnNbnBhdGRw2cEEYPFNOzuJq6sfMoHGD1FLipp4PLndO6kj8qi5HWus5hhxQcY60+kxQAzbxTSDUvApDzRYCPJ9acDzSEYpM4NSBODRimK3FPGDTACKbmnnrTaACgUlKKADnNajKskdqIucDB+uazguVyKuaddG1JYR723cH0poD6L0lw/hzT5shjJbxYBbH8NPurC2nUefaQSFkClmAYYJzgn8OlZXhSbzfDGmtOCP8ARv7ucdStbKsx27Az4HHv9K42rM6kyOOCGCPbCsUS5x5aABfrgU4IoAwpABz8p74poBLYJP0HWnSyoj/IyyEHGcYBoBigFo0RyVUdA3fj9aWRgC24g47j+dCEqoJXjryOD9KVUySoCqRgEE8n6UgGRxoC+d20jJBPH4UoLb2kjYBQQCAPuj1pcBSCdwGMHHfmnbwuwqwDNxtGcCkMjCsHw0glV1Bz9fWgPiVVzu3Fcjrn1xSyKQRI0fOM5HcURxbm4UZJ4AGdvFMCVk8qRlEeRGcAgkYz+tR7wN6IBjOQGyCD7U44MR3gqx4JP8xSwKpSRJJTzwvyg5Oc9eKQxrOxwXYnGMFvevLtVgNprd3F/dlbH0JyK9Rf92jgsYw4wRt54Oe9cF40t/K1uObtPEDnGMkcfyxUT2LpO0jMilx3qC/uSUwD1pFyBVS6JMgHr0rOJ1Seh674dhdfDtm+zci26Mzf3asWFqLrxTuABWCFVHOepJ/wrMu9Zg8L+F/7UZJZI7W3RCqdWJAGAD796g8D/EXw/czh5Ibi1FwwUySqNquBgjIPTjrWlWEpQtFHNRnGM7yZ62ZVsrAKTgtzXGeIb4vGUQ5eQ7VrqLsfbCCh3RMMhgcgjHBBrgr24SbU51HllY/kXce/cj+VcajzyS7HdKahBy6sjELxhkEaZXGMDOR6cfzp3zQNukBCcqM8/pTMBJFGW2nq3IU//WqVxHNKCuxSxzkNgY/lXoI8sUwuiq2FSOb51XfuIH1pQhKlim0YwD7GpGlYQrEdi55Unnbg1ArHHmMACCANxzn9aAJ45MIi4Uhn7tnjHpTJEMkj52jkn5SQ3PSosCRlwMFR0PQn0qddsfy7XHHA3fKRmgBUiKrtDqOMYOR70SFfK+RycLj58gYPJ61L9mC2qNvBLgkc5Ix2PamsoBQ7dxA7E8A+tAyJSQCI8tuHTgVn3Cb5pU9e9aSs20qgwFGTnv8A/WrLnYx3ThiM9eKaEyjbuQzRP1FSTIbhNq8Sp09xTrmFZlE8R69cdjTIrgBh5oww6OKGJFSOdkPzAn1qZpJEj82HLJ3HpUt7ZNL/AKVbOMH74HQe9VYTPbtuCAr3x0NSUIbjzl3D8aFkpZltrh99vIsE3dSeDVO6g1CMbo0gK+u44pBcmuGKyI47Ggnzrn2A5+tYt1rLWkR+2wbY16yocgVpaXOs1qJwch/mFGo7jjlJDV2zkxKFBwGqrKNz5HFLA22YY9aLgbByKN/rT4gHA9xUNyuzpTAXzcHiui8NNEtlqNx1mCbI+cY3ZUn9a5VXV+DxXVafCLPQjuQia4kUnPGUCkj9TmmgZJIwiUxA5RiAwD8k+w7VTdV3EYw4xwO9PkLLjY+GxhiOvtTQyI4wSWH3fUD2oJDfwQSAGYncFBOffFed+MmI1S6zh87c4/3RXoagIAyLt7jArkfEPhjUdav2ktWhCOFV2kkAKnp06n8Kia00Oig0pe8Z97apB4A0SVVRJ423btvzHepPXvW74C1aa3vhvfdu4AHArD8cubWz0/S8lEiAYnPZRtU/zq98NYYpLt57iRnKN8gJ4A9fes6m1zpots72/uFur2fO0Ybac4qs6KBgsck/wrUs0iM8sij5WJb2GT1qKNd427sfw9eM+pz0rWCtFHFUd5sYvVw67lwPYGgTLu+UeYRkY9v8aXaonyoC4GBx1okVWG4Elc7t3TJqzMRHZXDAnIycj1FDL55JZjv649aeNzYQIi7juCDsPUVFwNvACnHXjIpABjAU4ypXDE9yaY2mWU1xDcPaRyXMLbw7oGKkdMf/AF6uBHeNCiqWfsSMj0qOVFMLuWbd79aAuFxbrc6a9tc7ljuYyjEYzj6+1eB6natY6lNbH5vKbaDjG4D+L/61e/RzJGQVhDKuDtPQ+ua8o1+wjvrq7ikGxhK+1h1X5j+la06vs9HsROl7RabnIxzAHINaMMxcA1nSWsltctHcDa2flYdGHrUyXCxkLzkV22UldHFrF2ZoE46mjzB0qjJdlgf51E1wVQ880ki+Ymu7naMA4A9KzfFelXemXFgLoMrXNsJwhGCgLEY+vA/OtzwhapqfjK0jm+aKHNw4xnO3oPxOK1fjF5T6lpMqvudoZFP0DAg/mTUSl7yiOMfdcjzyBB3q7EAOMA/Wq8SnoKtpnHeuqC0OSe5ciiDLxGhHuKlWBFIP2aM/QVHbOUyOcVop8wUheRyapq4k7EaRyjPkW8aseCSgxV2C2lD+ZdS+Z/sKMAn39qdBufqcHPTtWjbWzXU6QqpbP3sDPHeiMOwSlpqdP4fWe9TfczAOwXauMfIp4AHYd66kbo5Vk+7u9CP09KwNAiWK6kD8KillKjoAMYx+dbgaMxblJkXnHqAK5sdo4o6sFrFseEYyM6vt4yxXrTUKrkFhuBwOx/H1p2F2oYn5K9OnPp71Fn59pAyD07GvOO8WWT5wViKrwvHOTTVkjZgEPP8AEe/5UiDzs7eoPbtio3jAO4x8HI55GfWmIsF+WXK5xg9MYPvUfmJK5jjGVU4IPP5U0QrKjBY2KKeWXHB9DQF+WQncccFuvSgB5UMpIGQe3qabcR7ZTHyQvGOmahaR1wQeRk4HX608yRM7IoJJIy2eOP607MASQBwxwMHP97FEyZUtv2kHnH506QiQfLKoJJIGAMf1pzRMygD5s5JBx0oEMtR9uuER3CMA20lsJj0yf8KjkR4nUSM7LgEehH0p0UkUkg+Ux4OAzcAGrctjMY/3cZfK8svI69cigCgAN42opGcgM3vxRI+Mj++c89TjvmmeZGZSrwlWHbjAx17U9jtAZujMQOenFMBFDRyrJGrhiwAYNnBHahGKTrIArf3ty5wen505FHCuqyf7pz78+9NmMaZYBoxgjC47+3tSGWGypeRHG4/Nwckg9jRVRXMZwzFo8jORxjtmimkwuQ7ikBO51UsC2Oh9Pxqu0mWByeOMnjP5VOBgIjYC4xkjk+5p6sI3SV0iYAgAuARn3pJiIAhMe4gnB64qU2rtuKNkKu4lcfL6k+opZJjM5KlQzHO1fuk+w6Cq8kvkDqwZxhs8n8O9CAkhKhgXI4Bycc/jU/lyoOQVZlyA6YyPaoFaMn91K20gEg9c+hxTnRZDvMjsx65J4+maHqMMlWYb0bHYCrCSOQGKgA/eG41FblZmzIrIq4UMmASTT5rWWNkd94APUtjNADgQkwVkYgH7rDGR2pY5HmdYljy2cBf8KZHB5xMkpxyTktn3xQsBQ5yvPI+bOP8ACgRIux5X+UAIMnngfWlhTfwVbd3x2FP3yPAbViQiEOQMAHt065ojSSE7njUgDGTkZ9jSGPDATLCokU8gYPQ+xz/ShirY3Pu3/M27PaopG3EMXYZODkZ49eacgEkAUIhCn7w4alYYoHDBJTHkYYZxxmpHUwrGm4OCCQNp6+tQyCaVC55VhyxIByD+tORNsxDOGAXJAIx9eetAicAhgWJ3E8EnI4pkhBdcnJGOKfGxwWWUxyDKjscUYVlZs/vOBjn9KBnzrrMPk6veoRgx3Mi/huNZx5rpPGVv9n8Y6tHjAM3mD6MA39a5rvXatjka1E20DHrSmjj0oEJtU96QrzSkUnWgBjCmGpG6VGetJjPRtH8CQ6z8Oo7mFAmqv5k0TbuZFBwEI/A49zXnoypIIwR2NfQ3hyyay8M6bAhCtFaRlwWA5IBP6ntXiPiywGm+L9TtgMKlwxUex+YfoazhK7ZpKNkmZQOaMUgNOxmtDMYetFOK96AMcmgADEe1aWnXkaAxvbLKzHIIrMJB7VqafbSXKQx2eHuvNUBO8hbjA+lG2oI9t8IfP4Ss9qcAMCcZx8x6V0DLiMPwjAA5B4I6VRsbVNN0m0sgmfIjCPt5ww6n88mp2clmK/MDgYPBP4c1yN3dzrStoSBgWYAgFlB+UZpqRhmG0gr0IGeD7nB5piz7Cx6Bh3Hce9OeExrnABb5vmGCc+o6UCJipCDa3Az/APqobazghuIxyCOM9Bz360xZZPukMUbAwDjPvzUeGdBsJJI5A9voeaSAlJDP8rgggcZwKesLTbYguGBLg54b8KqL50Y+8rA9eRnnt71Os7wxsFIJfAycZOOaQxxJDt8x8s9R0OM44qRY1i+YiQArtUEA49/aq0sStCSu7eCCB0GPWrdtdSQNvAikVuCkgyffPNMBgCqNxdFdRnnqcdh70OcDALDPHHX3qNmWQje5EYJVF68Hn8ae4Pl5ibKduSQT6/X2pDQ85Ef32cjAUuMg+pzXM+ObRpdHguSDm2cKD6Kev64royx2qobOfmcLzyDjpVG/t2v9HuLUDcZEZfUkjkZ/Sh6oE7M82U/JVNyXv40AzlgMVZhYlMHjHWrOlJAuprcz8pb/ALzbkAuR0GTwPqaxirux1ydo3JvHWrRatrKaXDO7afZAIVibaJJB1JPcA8VS0zSbCK6XzZprSBs5eMb9pxwSD29cc11Gkaj4Lt4UibS9MLA4czMZXJ92JHP0xWj4i8OaVqOnfbvDatFKi7mtA5dJB/0zJ5B/2T+FenFqKseVJNu5heF/iNfeCr6Kyui1/oUjBShPz22T95D6d9v8q7EPBLcfIAV3s6v3Zc9f8+teJ3sg89EfBSQ4AbgbvT2r1TQtTk1HSo5RbJAnMQiDFioXA5Pr3/GsatOMXzI1pzlJcrOgEYxGqsfmycHBIHpTNjCXCy7QCeqjrQqSeTE+0mPJXcQBuOe3/wBekLuzuzLs54wc5/Gsbmgm7zGVW6AEllycY/p0p8eRlwRtPGMUwSHLEKCTk56c+3vUyyedOzyBpB/FjAb/AA9qYhYm8ti4GdnPPOc8U5Vk8wGP5eo+Ujp3P61BcmKTCJCFWIDlmz1PpgH86ijJMe4sB2VjnBPpSshliNzISqsWx1AHtzT2k3yAKWI6EcEiq+5cEPsDZ2kBe3sfWp90a4bcRt4wSeee2KABGbzDKrENHySTg88YxWZfxBrnd68iteMIp851WQsfcfyPasy/YrNubqRz7U4gzPjn+yyFXGYm6+1TSWwkUPGcg96iMYmUqT0ptpNJbPs6oaYhqvcWcmUUj1x0NPZ9PuRmWEwSHqV+6a0hPEpAk+UH1HFKba2uOQFb6VNguZB02HG6OBJV9VbmoJEaI4SzfP8AvcVufYYLf5gxT6Go2YyfLECf9o0PQDjde05b7T5FuFaIAE4qv4Xut+jwZJ2qgUZ9uK6PV7YC2k835gVJc+g71ysNnPo+oT2ksXkoGMkSg5Hlt8y4/Aih7Ab7OGNCHLjFUFuR0zVqBwxyDUFHRWrb4l9aLr35qHTnB+XPNW549yGqEZzQs+DGDkc4FdZFf3E+jafFcDDRq23PBdc4H8jWBpnmjUIVjUO7uECnvniug1GXdqflrFIFi/dKu0/Lt4+tOwNkIDJGXL4BY7OOf51CshjfJUAgkqV4zUuBJ9wjnC/N3+tQE+XLjk7WIPGQMdaBEpRo2PmN5fT73B/T61mahqhgmS0SWOCSZC4mkOAozjr3NaSEtuwwDbRjqM/0zVXUtJsdVbddxb9mWDBthx9RQ79C4NJ3kcgB4blvDLrFxdXrgkSAHCuex3da2LTUrvV/Ks9FtzaadDhTM64AUeh7mr8HhfSLOTdHp6Sv95fMcyAD6E4Nau7bD5IACN6Db+HsKy9nfc6ZYjS0FYWOLCE7dqqdu49KCAEUhdxHXPOefSmhpAvkja6kjJbGc49aSUYJBJAJyOh+mCO9anITBvmQEkn+Ingj0pTk8oQRk4x1A9PeoJPmj8wNwuBg4Bz9BQshjQqxwozucITkdSMAZpk3sxCExnHU8Uso3DaUyCpXaBwKm8sKibPLbeAwZT29SD0PsRTJcBskHdjjvikMfDc3KwG1STYjgKUYDB9s01cQS8ByQOFz0P8AUVHKiuhyAY+nzdvfNPzI0ULFwSoAB3du30oGKh3PI8hJYnIxjH5dq801Vx/a93j/AJ7P/M16WofO/cVBJwM5wK8r1aT/AIm12c/8tX/maiZpTKlzFFcJslGR2PcVgXVm9u53jzI+zr1Fa0lxz1qAz5p0q8qenQKtCNT1MZshv3bB/QA4P5GoWkY8EECtr7PaStloV3e3Fd14B8Pab5Ut61rH5iNiN5F3bT1OM9Cc12LFReyOJ4WS6jfh34avNHtbjUrlBHJeoioCPmVOvIPTJxx7VF8TPCt/qkFvqNqA/wBhiYSRAYO0ndvHr7/SvQDkkjO4noKr3y7tOvFEjsPIfbkdPlORWPtHzcxr7NW5T52WMg4+6w7HvUyOVwHUg+hrqTosGpW6k/u5QPvD+tZVxod9Y7gY/NjzwwG4flXfRxEZaHHWw8olRGBHDD6GrkEhDKMVWjiRl+eLYQcfK20/kc0+EIsu0PIoB/iXP9a67pnFZo2lYMBjCsK2NKlNm6yzF4/OwAwGeM1kadZJfs0X2yKKRRnHluTg+mBzWpoxg+03caz3d0tqoGNvlK5z05yf0FXF2YnFtHZ6Lcyf2qgSPzd8m3zP4QuOWPtzW3dKVuAxCxs3Kg4Ib8KwLCzvZ7zTWECW9tbzS+akfyfLjAPPLH3Oa6Fo42DvGzO7HJBXA69a87HTUpKx6GDg4RdyLazYUx7SeAOMkj2pPk3yKZPn5VlK9qc2xwmd+VPzFTgn25HWokwJB8uw45OTgnp/n3rgO0riIIhWF2QY5OcmiMA8ID8uAC3Y1Kse+QIyjK9M44o2ZlzFCibuSeTn8KAJHVBHIpi+Y9zkZHr9ajmjKwlnEjKBxzg9emcCnG4eTZGqpGBglwwGcdsVGDvfLAnknDL3/rQCEIZI8FQSeo9KY2PM+bBwAc5GPwqRhtDBQXIAJ28hc/yqvFGkZkZFU7sblx1PamDJmmVrj94p3qenQgUxNwO0k8jOc/epWG5hgFe4YYO78DSqiO5coSTlW2/KMfSmIbiWDKIwVAOSBwPalUs3yxoUY8EqSA31pBKgkZdoeMrtXzBgj8qskhbZxI8xAG1dnT15+lIaKvlAyN5ysCHz97GQetOkBAxIXY5+RVXIAHvUZZ3TfuBGPmByDx3p0cjPJGZAVUA8jg80wIHkbzQ4j8oDIk5wfbApd7Nt+7JvOSp7EetSvhVd03bSc4JwSf8APaoCGLtgqHxjnAH409xEdw73G1ycEZxt4xj+dFNmh2jYdnmNlUXgMPcUVV0TqVVneRcLlgOpNTPtQph1kAPIGf5Glhu/LikAgSQkAZZQWUf7Pp7nFNkk3gTSBixbAXHUexqNhjkk8p8hQQSSAfXt0p0nmTMdqgbeBgEkD1JNRx3DorOEVhjGH6fl1piMC5bcoBJACnk/gaAJUbYzbSeuQTjaan3szqzcDpwM/pTbaURRO/l/P90bgCMfSlVkJ2vMsSnOcL/hQA+0OG3KBuyW2gA5NSTb5n5LF8DktkY+pqFXEVum10cFuEViWH1p6yM24yDbkcs3RR78UutxksbFFcLGuxuPm55+tPwjgpIPLTb0QfePY1WOSVZSjZGQmcYqfG3CttQsoYDv9aljI90aSiNNrSDls85FWSu9QCwQMS2Cck/h1pqGIq2HjzzuO3JX0x6Usc/zpvkKA4AOOQP8mgYjJuYnaN3GcdqfHmNMBMbjuOe1JJgOEV92MklSMHHT6U1YvMDEKQOM5OBzTuIdGFjZShWQhckMuQPagAxk4YDKHkjrSB5CI0yCIwQoVAMZ9+9JwyEYCbVJJ3ctz0HH86Qyfynwhkj4PRscHPrTPN8tyojB3H5SDjA70ix7WVVfIbJbBHI7/jQ52w5Jzu6A9hQB4/8AE3yj44l8sEAwRhs9ziuKbAJrqfiDdrP41vNoI8sJF1zkhR/jiuWk6muuOyOWW42gCjGKOc1ZIGm5FKRnvQFAFIBp6VNplul1rFnbyvsjlmRGbHQFgDUeK1fDeh6hresxR6fGC0LCV5GOFQA9SaT2Gj6CcxHLMyAINijHIrxr4r2v2fxes4Ur9pt0c+hYZU/oBXsxu4t5klZAN2VUjI/KvM/jLCSNInAJXEqFiMf3SBXNB6nRNe6eYKeKkFRA1IK6DnHHpTScCnqucAAkntXT6PoFuirNfL5kh5EZ6L9fU1M5qCuzSnTc3ZHP6fpl5qkuy1gZ/Vuir9TXqXw88IRafqq3U5E88Kl9wHyoegA/x9qZaoqoqRKFXsqjA/Ku18PotpBJCeJWG5v8K8+tiG1ZHpUMNGLuy+F3sRkLuBwSuRmgDG3eSSvBU5H5VGt2kLbXkiOV6OAQPce9MW5hdwUdAWGdq8it47HLJ6jpI1jkVg20theP88VIx2gK64UAHKkZ56nFNYRCQh7n92fmyVIyajVg6nkLk9SeD+JoEQ3cMFyWTAMZwPmHP+c1LZ28hiMEG2UoCFXOGA9ue30p5jRoAVkBJyQuOcetClEUAHL7v4O//wBagBIMLlWQuqAlgWGSB6ZqZjHO4+yRzEKm7cw5Vs8gD6VFu5VkYjABYj+XtUoAMYAj3HPZiOMetA0IYWW2dxIpf7oBb9SKUblXYXIb/YUke1NTyyyRyhArkbySQD+IFNDyLOyyZByV65PpjIpCJSUjwp8z0Oz19QcUNEUdQ6bQ2H3Bs47dKaN0jq+QSM7cDpik8po5g+4hxwZAew9aQwkQoAGXJTJJA5Xn9aJJ0WRVjdXO0AkjIB7fU+4prlGkDKvGexP61Vu7w6bpNzqDr532eJpWVOCQBmmtRHnl28J16/jt33xLMwU4xznkfnmub8RyypcRR5IjK7uOhOantdftXmluZFIeWRpWWMcDcckdexNVtY1O31GBAieX5bZDuwyfbAz+tXGnJTvYc6sZU7XMkKzDdkfnXReFfFN14e1CNixe1Y4ljJyCPUehFc/CwL7Tnj2qRgmTwG/CtWzmS6na+NLKHVpoNXto1SGaZ47lF6LKOjD2dSG+ua2vAU9wYLjT5LdEgssbZg3Ll+eR9O/tWd4MiGv+GrzTtw85wI1z2lXmJvx+ZD9VrY8HRyJHLcsxTdGYGUH5g6NnBHb7x/KnJ3gVFWlc61iP3ZQGHoVAJPPrS3szy3U0gbCytvJboG+nSq4kViWQHcqhV5II7VE7TSRMmWXauGyThhn+lcxsTRpIEK4YhuCpGDg8ipQi7uZAuFznt9MUM8bQ5eMKykeWwOenY0AsHO4ZZ8fN060IY6Zv38ckS5XZ86sQMk/4f1olA8wbURMclFaocl5SpeNe75Gfw+tPV0OwjbJG54BOSf61RJJJLHHbPMySHLEcdVPbK9fxpqgCMLGWZsZ5PIHvUizb2fCSISAWLsDlu3NCEM6M/wAjKctjjOPekxjo9xRirqGZlCrkg/X+lUtSQs+AwweeDxxWjGuGO/KhmyTxnHrVTU2/fRysMLJnnuenNOO4mZMcgc4HDCntGXGTwaiuofKlyvAPSporj92fMG7H61VgQ+GVSmyQZoZPKbdFmq7OzybtoA7YrQt9skXPUVIFdbhjIPPjyvrVwFZEBQjFIw3jaBgUwKI/ug5NLYDO1/8A5BU6gfM6lB+Ncvr8skWqRrOhBW3hVWx1AQda6zUF8+IjsgJ/GsPxuqLq9t8pw1ugPvjI/l/Kk2UkYkUnmEYrXteAKy7aNV5FacHagLGtYylJc1twneoBHBrnbc4kH1ro7H98yIAclsL75poRuaFpEdrOuozfdy4hQj7xCkls+g/nUF5PJcai80cigyEupzg5z1Hoa1PEUcSrpsIkcJBE4GOjDgHj1yDWIDHGGUcrnKkdTx+mKdwsQLHKszrvXCt8x3ZUjr171blhkjjjSRUVGJKqOp/2s96ZKF5CDAIz84+Ye1OheSBd0JIyCDvAbj3z0pAV18t0fasgVOoI/wA8VYiYJjIUA8qcfez61AkYnO3Am6ZTnB59qevyhgN77Dwx9unX0oENlVxby7SEKqTw2Rn0/wDrU+3WVIVDlWbaCT1//UadMQjhmKkk/MFx1+macJ0dRsjGemW70MYxsLuJk8vdjIJzmjBMaKio2RnHTvilIT5wA3mpjKt905P+FNVk8t5CpSQttG1sgjpg8UkA9PJkiJUuJV+YrtyPTr2pmyOULGm8SYPGeG+uelSxxbvk3EMcctwM1I0aMFQkrj5dx6AimKxVklMB3F3dD8mxRkg4wDU6iMDc8ZkK/MSpwMfh3/OoXUO4zIXJGf72T6e1TqTLIVXftAyAoxk+4FAWK8Y8wNhjtHUE4yP/ANdSwAQhD8rggnB6AZpCCuG6ckNjB3fQdaFdGJjCshH8SnqP8RQAZw+0BuufcV5RrK51W9/67P8AzNetXHmCYPISzkjcx5JPavJ9TkMuq3bHktM5/wDHjUyNaZgSnBOar/N2rTmgBYnHWoVtxu6VlY2K9qC02017J4YtFtPDkEW8ozoZGTGQ2Tx+Nec6VpK3WoRIODIwWvV4lWNEUAogXaAfpVwWpnUeiEILShVwM8HJwPbml1OQnSp3Lk4tn5DZxhSMU8IzFflHzEVn6o6w6XfJ8+VhkGGHGNvrWhh1POtOJEa/StdGyuCMis2zXagGK0F4FYs60hHsLS4zvgQk+1QN4ZsXztBTPpVxT3qVXINVGrOOzE6MJ7opReH4IJFlUkMmMHJ/xrq9E0m1gs0uPs8f2iUmR3xk89Bj6YrGDmQBAOW4Fdau37OIQvyoAu4jHoMGtY16kt2YVKNOGyLJ3oT8h3Ecgjp+dIZi7tkMi5ALsc1AFKjiTI6Z3ZpwclGfeq4XdjOelG5JG7rITt5ZjyMcAe1MUq8jLk7h0zwOPQ9qkmKzncm07snIGQM+3ao/lALNww9/1ApAPkVnDOckhhkgggDtx1qEI4JUspXbzk/dzUogiaBZWuip5+VkO38COP5VF5gPCoxUckkdeevNNIRAY12lg4VcYPcj6inCJgoyRLtzjjFSQOomSHAJZskAc8/zpA6xqcxAsnHcN+HrQMiLsvUYHYYwaVtqoRLFnqAFODnHXNPGQ5Yyj2DYz9PwqSVgpUbuq7iRzn0PFAFcNhFwh7D5uoz3p5QkgyKRgDByOR7Uu4FFDLhfc9+v4UqBvlCgtzuOzvTZIkcCbQrz5cN9wr098/SoFhDyebudGx8rAhj19O1TSbtqjaI1XJ2n1qOTYrrCNwLgHH3s+/bigYIHV/3mz5wQd3TjuMd6YyS42qiD5c4XI49ef6U5yyszBsMnVcZzSQM08PCKDt+VHYADPcGi+oWGRuBKDKAwUkqQc/nTI2a4TMXygg8Y5IPYk06WIWcqM0DKsx+YqcnHXIB4/wD1U5pokkIVtoU8HGD+OKYiNoTM6qFLJjIJxx64opwYLIDujXAyMngkcEdP0oo1AwPPXa+UjdiOu7kfSrEUsgbdFvBQbgwH3fpVrVbSC31S2iiiVUaBHI9SRyaitIo5p7dZEDKXwR609xDRIpKtK7vwOf6VMDbPu2u/I3D5QwJ9M/1qFlVJ22gDr0qwoBjUEdc/ypAT+Yj2iKqEYbDsWOT9eabgI7FTtTHrzSyRo7bSowqDHtT4DutskAnceSOaQCeXgb0tSFkXI3rjGOpB6UsbJFbEks2Tngj8KrzsXmQsSTtJ6+9NJLYJwTnrjmgdy1ks+8oecbv4s/4VIrPGD5cgUEYcY6A9hSQquxWxyWAPvRB+8jDuAx3d6QxwmlKiNpPkxkBjjNK0YaJeWKKdxTGMn69cVGZnSeUKQAAOgFTpPKASJGG3gYOMA9aAHoPJcru2SMMhgw5H4095RIDtEm04PP8ACe1VfMYXAiB+Rm5GOvFSRkmcA+lIY/uFG35ucFgBx1pGfcF3P8vQBaYR972YY/HrSPI0bFEOADgfnQBak2yoSoY9Np6Y9sUnloSBIGcAHJVduD2pQB5bYGMHtxQsjR2skiNh1bhu9IDwjxlpF9YeJrma6jcxXMrSxzY+WQE54Pr7Vz8o5r6WvrG11DSY4ruFJ0nBVw4zkDp9Pwr5z1SJINVu4Y12xxysqjOcAHiuqErqxzzjbUpAGlHBopK0IFxSgZpR0rt/hxo2n6pdTve2qXBiGUD5IH4dD+NTKXKrlQhzOyOa03w9e6n+8SMx2w+9M4+X8PU17l4c0yy0jwzZ2dpbbHkVHkY/8tGIyWY4rH1lVS3KqoVVGAAMAV1iIqaZb7RjEKHj121yuo5nX7JQEURxFi4VFTI9dxH5cVm+ItCg8U6VLZXJ2qTvSQc+Ww6Ef4d61Io0ZkVlBDYzUtyxVWK8HJH4YpXtqTa+h4hcfCjxCk5S3NrPGOQ/mbOPcGqOo+A9U0dYW1B4I1mzt2NvPGM/zr3yVRGF28ZAz75rhviMAqWIHQF8fpTdV2JjTjc8+s7GC1I2Luf++3J/+tW1bgsAAKoQAVtWAG4cVzyberO2CS0Rq6LbSSX0SgZwd1dpa2Mlq73D/wAQxWb4WjTzXbaM5AzXWamANNfA/hrjnL3rHdBWjc8ZuZGklkMjvnJ4PPfikjcwrgAq2fXmo3GTk8knvTUduRngcV7qWh823qaRuS8UeGJxncNxBp41e+ihKxXMqx56buB+lVJeHOKhIzGT+NDihps0otZ1FGJE5VwMDCjPNSQeJdUQribcy9MgCshMlskkkDjmli5gcEDrnpzU8qHzM1v+El1bBAnRMnGQoH61BLrupyAu+oTFiRwDjP4CsyYnYPoKaPvfjTUULmZojWtRcnffzE56Bj/kVG2pXrSbnvLjzOnDkk1UHAYgngGoQ7DaQSCMkEcGjlQXZoHVr3YEF9Oqg7sBz19ah/tK7+99tnJPP+sJ71UX5pBnninSSNtbpwAOgp2QXZ0GneMbuyBW6aS4VeQf4gfTNW9e8SafceDb6Qlla4heOON/vk9Og6CuGdjvdc8KMiqN27eQ4zwY2zU8ivcrndrGCfLW4yw81OuAcUtpbvczeWskUYc4AkcKPzNQ9qFPzCtjI2ZLFYYV2SiYrw5ToD2APemBwq7D976Vq6OA+hXe4A7nUHI9ASP1rHuVC3UgUYANYS3NlqrnQ+EfED+GtZ8xo0kt7gCOVG6Fcjn6ivUbmzRL+LXNMmEthqD7bgRsCu8jhwR3zgN78968VA/dL9K9B+FFzNNcapYSSF7VrN5TEeRuXo3saSKR24YBBGnzcndnipJDvim2NL5btgZ7YHqP8Kiu3YXm0YAkjRmAGMnHWmW0jSW8jMQWXABwOBWFtbm1ycBVYLvdQTgkr0454p7YwWL5AxgYOcd/pTIvluNg+71x71Jvba53E+YPmyetMQxjIN4UBQRnLHnHt60sS7dzLhAo+6RknNPnRfPZMfKFBAzxQQNwOOmBQIe8kqwxNhlXhV+UfOeTn+maNzSmJY8OzHLAkAD1/nS7FLqhGV25wenWmlmW/aEEiOPO0enOKGCJFdgA7nYwwFBboR6ZqlrMm6GLGSw4wRjFWWH71ojygUcHmm3MSPZQllBLbs/nRHcGZo/0i2wRhlqsAyt82MZqw3yPheMjmq7cufrVsEW0dSoBUfhUseUO5OfUVUHDKB0NXYlGW46CpGSk7/u5BqGQnBUdT3qXJCqfWmw/NuJ5OalsEV5Y8qkQ6uQP1rnvH0gOr2zqrKFiwN3f5jXWphbhGAGQwxkZrl/iMcXVioAAEbdveplsXDexh2zq8YZCCD2q/E4AGciuWs5pIr1QjEBjgj1rqYuuKE7jlGzL1s48wDNdr4Vije+WQllaL7hPTeelcUg2qGHBHep9Z1G7tPCVw9vO0TzSpE7LwSpByM9qd7akpXdjrb7Wl1vUJ7mF8QLJshYdwCRkfU5P40oXKLgPIcszgdsdDkcisHwqoOiQLjjFbMQ/cggkEhwSDgkY71MHdXHUXLKwRzDeoZHdmPfpinhpArwxs5iLEkZ7Z6Yqmrs1sCTnByP0q7Oo+zMecoBt56VZmIqqeZP4DxlsEjr2p8Um2Mtv+XkHABz7ZpYgJYWDqCAuQMd8darA4MyjhchsDpnFAFhFLqZFQEK43dMr7Y+lLvRHdzvABGCMHA9CPeh0URLx1jDfjnFNmkZJHjXAUJnGBQAxTIseIz8pO4ZXnJ9fb2p8vySiEpIxHzEleM9uetJCzOkZY7i67mz3I6GnF2+0wZOdzqDnnI96YEhmlhIySMYJVMhiPr0PWmzDhSq4B+YK2PmHqfSnbyrAqcYbjHGOc1PZwRzWsk0ihpPmO6kMqli6tw4cHcMDt657U4qqwFDMdmcDJOMZzTMBo4yRyVOccZpyyNlWyMl1BOB0piF2+Y0r4LTZUg9iAP8APNNiEbsSQ0Ybk5+YHPpx2qCaRsypkbc5xj0qeM7bYzDiRW3A+hoAewBAjZlbPb29c15DcD/S5ucne3869hADac8xGZN2M/gTXjh5lYnqWNRM1pilMr0qMRYbpVjtQgG6oNjU0BhHqtqSekgr0Iqio7EOfL4Rg2eeM/1rzaxJF0hHBDD+del3LlAHXAJx2q4GNToKLgG3D+cZc5ZSvRfQ1U8RRSLoeoPI+9mhOZAclunX25ouJHVomU4Jwc0viH914buljAUGNwQB15qzNbnBWicDNaCxAjFU7XoK0YqwO1IgMYVsYqVYd1LIMcirFt8w5qLmqDToC2pxDcFw2cntjmumMBkUnngZ6E5NY+nIv2lmKgkdM10ECh4rvcM7Y2ZfY8VtTehyV/iIVkTy3JHLgAeq46/X8aVYJR87RkFgGKgc/hTYSZHbfznrTbQBreUH+9+XNaGBI0IEijhCowcnAAPTNUyA3yhkUKCu4c81cljVbGKQD5nmMbH1X0qlNK4yu7gNt/D0poAYSiMhhnJzwePypmMsQvz54PYip7VFkgud4B8uIMuf4TuoaGNhMxXkNjOaEJgyvKV2xgSKR8p4J/8Ar/jTNv70tH5ocHdnOSCOuKS5Y/ao5OA2xOQMdhTSPNi3PksnCnPIoegEhtpHkW4LqpYtgu+3eQOeKa8qm3lZZArBeMcA/nzQkMUsKh40YFWY5HcE4NMb/XIuBgkDGOOlMCZ5JjaoCwOVL7uq9OmR1qOJXVlxkkjIKkHj29akkjVOFB2sB8uSR+A7UPEkLuY0CkKMY7c0hDXc+TGpVGI54GTyMYOe9VTB55YFPMdMeWUJULjkg9c0trl4LgMzMFldRkk4A6VZwNquBtIj/h4/lQMhXbJHtSOUbiNxc/oMUwyfuzGIdpCdeCv0q7DGgEXy/exn86akaBUAUDKt/wChGgDO8lJY4mEbuEbIBbke2PrTJzM+4BF2vkHjJ/L1q5gb34+8Ax+tNVi+CTyBjI44qthWuZ5spFlQCUw7XGcjIz3OD3orRvUEVzFEnCMgYjPUkcmihSDlP//Z"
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
