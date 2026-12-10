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
                    "ゆいが撮ってくれた写真、すごくよく撮れてる！\n\n"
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
                    "写真に写ったカップの文字と、あなたの返信を合わせると、"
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
                    "ぼかしたつもりの返事と、写真に写ったカップの文字を合わせられて、"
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
                    "でも、写真には、飲み物のカップに書かれた「わくわくランド」の文字が写ったままでした。"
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
                    "写真には、飲み物のカップに書かれた場所の名前（わくわくランド）が"
                    "写っていました。"
                    "顔にスタンプをつけても、背景の情報はそのまま残ります。"
                ),
                "better": (
                    "投稿する前に写真をよく見て、場所の名前などが写っていたら、"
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
                    "写真のカップだけでは「わくわくランドに来ていた人らしい」止まりだったのが、"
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
                    "ぼかしたつもりでも、「近所」という返事と写真のカップの文字が"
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
            "本当の世界では、写真に写ったカップの文字から、遊びに行く場所や帰り道を知った知らない人が、"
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
            "場所の名前が写っていたら、ぼかす・切り取る・投稿しない",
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
        '<span class="chip got">📷 写真の中のカップ（わくわくランドの文字）</span>'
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
                 caption="写真を拡大すると…カップに書かれた「わくわくランド」の文字がはっきり読めてしまいます",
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
# シナリオ1の写真はAI生成の遊園地写真（カップに「わくわくランド」の文字、assets/ig_station.jpg）。
# ファイル読み込みエラーを避けるためコードに埋め込む（assetsフォルダ不要）
import base64 as _b64
_PHOTO_B64 = (
    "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"
)
_PHOTO_ZOOM_B64 = (
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAYEBQYFBAYGBQYHBwYIChAKCgkJChQODwwQFxQYGBcUFhYaHSUfGhsjHBYWICwgIyYnKSopGR8tMC0oMCUoKSj/2wBDAQcHBwoIChMKChMoGhYaKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCj/wAARCANmA04DASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD5fkDSScAknsK9h+EHwmuNamj1TW0aGwU7lU/xVs/CL4UGaSPVtfj2RKcpG3evoBAiwJBboI4EGABXJVr9EdVGh1Y22WG0tEs7JfLt4xgDrmpFIA+Xn1NRvgYAFSxjK4rlv1Z2WtsJGdxxVK7yr4IqzITG4qK42ypmmNFNpBsK+tZJXZITV273RjcOlUXfcKTN4mrY3OFwDmuU8ZWzbxeW/MinkVsRORUd8BIh3c5FRJXRpTfKzE0zUluIVwfmHUVbMucYrlr6OTS7wyxA+UTzWta3qzRBlOTXPJWOy11ct3B3LzVLJVsHrU5kBHJqvJ1J70hpEV6d8RFS6XLui2E/MKgk+7iqlvMYLjJPB60kU0dHA4zgnirqTBBkGspHVl3KeDTXlPmKoOc0GdjstKnLgV0NucrxXJ6UdkYrpbN+AK0iznmi7g+lSRx85zzQp3Cp0XjNbJXOeUrDQmOc0Yx3qTbnik2Y5zRyk8yZHnnFc548j3aSZVHK10rKQeKwfG2B4duM9hWFXY2oO00cBa3INvljzUdhK11fBE5UGufivv8AR8Buc4rrPClsFi86QfM3SuWG57c9I3OvsB5aBRWvASVrJtea1rccV2QPHrO7LqdBT1YdG4piHHFPlG4c8GulbHG2MdSCSpqB2PIbvUn3e+ajfLcYrORpBkb42nHWo1fDYqRgQOarPxk1izdamL4hxPKFJ5FYEllggrzWreS+bdPjoKiNTy3OuMuVGQ1sd2DwKwPFesLYQ/Z4G/fN1rsGTccd68i8Xhx4gmD546U1DUUqlkZjs0shkkOWNOYgAYqENzTt1dMY2OZzuPVuanQg1WU5NTopIoYrljI20q9famKmByaGbbU7hctRuAalMgrPEhzS+b71LQ0y2z80m6qol9ad5lTYtFkNUgqoJBnrUqv0p2GWkOKmQmq6ZNWYgemKdguWoCcjitCE9KpRKfSrkQOKhgW0IqWIZIHqarJmr2nIZbyFAMktULVilsenaJALfRIgRgkVHLktWpLGIraKNegUVQkTjNexT0iePPWTJtLQPOq1Nqg/fHByBRpalWLkdKr3DNJK3HFWjJkunLmXcB0rzn4hnzNcwP4etel6eAkTueMCvHvEd+tzrly28EA9a5q+x24SN2UWxgVE2M0rSp/eFQvKg75rgPSaJAQaUetQLMufusfwp4kY9I3/ACNNEsVhznNMZsDrQ06gYZWU+4qNmBGVNMQ8vxUEj0oOeKik71IyncHIJrV0uXMa45rJmGcirGkyhJthPWs6mp3YaVmdbazDGK2bK424Fc5A2BxV62lIIrFHbLVHY210Mda1LW4JrkrOcdzW1aXC8ZNbQnY4a1O508FxV+OTeK5uGbnIrVtZskV3QndHmVadjSlgju4HhmHyMMV5f4p0KbRp2kjUvak8Edq9PVxwc0l3FFe27RTqCjDBBokrnNGTgzxF0VhuByDVW4iDj5e9dJ4k8Py6LctJEC9q549qw5MHkVg9GdilzbGNNFjNZlxHnNb8yZ/GsyeI5PFK42jn7mHmqDxlXyOldBcRZUmsuaPBq4yMpo4XxJY+VfLOg+VjzV+KwWdQMYkABX3rQ163EtsSByOaTTCZ7BHXiROK2cro5eXUv6WUu4Tb3C4deCPWqF1pdxpM5ubLJT+IVpm3LbZEO2XsfWtG3vFdfKulw+MZNRzGnLdHn+tCC7UyoNk38Qrm8kMa7vxFYKjNJHwDXGTqoYqwwfWuiDucdWNmMjG4hh2oeUjhhSH92crzTJY3I344rQ52JIdw+lV5W4BPUUbyGweaY+XNaImLs7n0R8KLz7X4RhUnLR9fzrsVB615Z8CbrfbXVsx+7jAr1fHXFePiFaZ9LhZc0ERsCaQDBp+Oaa3BrE6GOU4bNaVmeRWYvUVo2rAYOaSFJaHR6c3QVuQn5a5eynAYfNXR2r7owQa6YPQ4asTN8xcFSoVB0UdqemShbPFU1cO3JqxE/wA20dK0Oa1loPkIK+tOgcYxmoJcjr0pquARiqFYsTYP1qCRfl4qRmDDrzVaWTacA0DSIpdpUq44rEuIyjkqeBWrcScc8VlznJODQzaKIvNYUrzB1wetQknOM1G59+TUs2SKWpxLMjAgEelcZNJNpdxlcmLPNdpcPwRjNYWpwCVTuHXtWcrM6IO2g+z1CO6iDK3PpUxkya42XztPm3wk7e4rUs9WWdeTtb0rFmtjalk5qncHdTPtG4ioyx3Y9aQFvTb8xvsf7vatS2O+7UjkGuYlHPHUVoeGrqR70pIfpQS0egWknQCt+yfKj1rl7VsMK37J+BVxMJo34DkitGL7tZFswyK1IW4reJx1ETY9qNtGaUda0MRjjPSuY+IrCPwtdHviuoJwa4n4sTeX4WnAPLCueqtDow6vNHh2jSNd3SQpzlua9d0+PybeKPGMCvM/h/ZMbxpiuea9Stzkj2rlitT2a792xsWnata36Csu1rUg6CuqB5NUvRjvTmORTYeacwrc5epDICOai5zU0jEcdqiY1Ei0MkOaoajJ5Nq7Hj0q82D0rA8Uz7I0iU8msWdNJXZiRvvZmJ5NPJ461DCRjHepsZoR1NCoS7gjtXnHxPsGh1OK7QfI/WvSohjpVDxRpSappMkbjJUcGtImM0eKvHjBB49KVeMZq3Npd1G5WIF1BxQNK1B8bYD+daox5StnHtR9q2cZq2NA1Rj/AKogfWpYfCWoSnnjNJtDsU1u1bALcmnl165ratvAtxkF5P0rUh8EAgB5PwxU3Kscf5qf3qXcCMiu+t/BFmCN/JrWtfCGnoADHkUFJWPKt2D0J/CnCTsVb8q9ptPC+mjAMAxWzbeEdFdRvtgTStcTmkeCRtuOFiYn6Vdgt7pyNlq5H0NfQNp4Y0W2IMVqufetaC0sIUwsEYH0o5DN1j51FnfqB/ob4+lSx219j/j0cfhX0dELRwNsMZH0FTfZ7Yj/AFMf5CrVO5k8Q0fO0Vrfnpav+VXoLHUWxi0evfVhtwf9Qn5CphBD2jT8qHSE8UzwWPTtTJwLNq2/C2mXv9uWzXVqUjBPJNeweVEo4jXP0qG5VAoKqo/CiNFcxLxLasU7iIyN8vQCq5tGq/GORmpQMniuxaaHIytbW7xxHI61TkhbzDgda3wP3eCKqtEN9UmZsz2tnexliB2s4wDXDn4cQyTM8twSWOScV6VKMR1XJ4rCrqddBtHCxfDnT1I3yFqvW/gfSYSMx7iPeurzTCeayUEdDqSMqHwzpcY+W2XNX4dDsVX5bdPyqxG43VbikAANWoIylORjX/hTTbuJle3UZ7ivP/E3gA2ytLpxJA5216xLdYFVpZRICCMg9qUoKw6c5J6nzhKHilaKVSsi9qaTlK7/AOJGgrG39oWy4A+8BXnxOenSuWSsd8XdXKsg5qsWaOUMOMValzVWXH4VDVzSMuVnT6fcLNErA1pIT/D1rjNFvDBcGJzhD0rrYJVODnismjvpzujRgkK9a0ra5I+tYytk8VPG5HSpuW43OotbskDmtm0uOmDXFQTMMGtiyuzxzWsKljlrUU0dvbzBgOauR4NczZXQwOa27SfJGTXZCVzyKtFxZNeW0d5C8M6gqw6GvJ/E+iTaNdH5SbVj8rY6V6/nJGKbfWEOo2zwXKBkYYolC5lGo4PU8Ek55XkdqhljBHSup8VeGrjQpjJGpezJ4OOlc4AGXcpyDWElZnXGakroybmHg4rInhJPSunkjzWXdwEZ4piZzOoRjYRjINYelq0F48TfcfpXUXsWRwOKxp4Sr7wOQatMxcdToLFFmtjG/DD7tQyxoxMM/Dj7jUaZJuAOMGtC6gWeL0I6GlcqxzerRn7M6SckDg15xej9+w969K1B28p4pRyPumvONSUrdMMd66aTOOuiGMgjGasb2iC5XK1RIIYCpGmaMBX+6a3OQfPEko3J2qFLYshJHSrUJEh+TkGrJDdCMClz2LVK+x03wcv/ALH4lSJjtWXgivfZYyrE+vNfM2iN9g1m1uVOArV9Iw3n2i0gIP3lFcGL1dz2MHdKxIzBBk1C0wJ4qVVXuc5ppRQeOtcZ6BDucngU5HlzipgQB0oiOHoKujS06N9wZjXU2OQnWubtX4HYVt2k+EwOa2gzlqxM+1l+chjzVxH5BFZG/ZKauxSZAroTOBrQ1JF8yE4qijbHwxq1byfLjrVK+Uq+aoSRb3ZXiq1zlBuxmobeYg/MasswkQ5p7jehmyy71NZ0km1q0rqFkyQKxrjIfpUOJtBpiSSc1A0hoZuMZ5qFqhnQhkrDrWfc/MDVyUcHmqUwqGy0Yt7EGBBGRXPXdqVffEdpFdPcDOQay7hOTkVD1NEzMt9UkhYLOOPWtS3v4pcEMM1k3NupJzVCSGROUJFFhnV+arHrxVzw8QNV4riob6eFsPkrXQeFb3zNYjDcZqRPY9OgbkVu2DZxXOxnDit7TuSKuJzyN+3bpWpBkjisi361oxSBQMVsmckzQVQ2OaVjjFVllp5lBXnrV3MWgZ8mvOfjNc7dGSMH756fjXoJcb68n+Ns3/HjED1J4rmrPQ7MKveKPhC3EVsjAckV2NsmTXLeGuIYgeuK7C1QlcisIHfWZpWyYGa0Yugqjb/dq/F0rqgedULULYNPZqhQ4pxPrW/Q5uo1iDUb9KR24461E784zWMmaocGwC3oK4TWbr7Rfu2cgHiur124FtpcrA4bHFeexu0khLdc1k2dlGPUvwlmIxWhGnTNVrVAoyauL94Y6U0bSJEWrIj3RlT3qONatoOBWiOeTOSvNEWGZ5YhwTmoIYS8wRAAR7V1d5heD0NUGt0RjKvWqJSM77M2Qp61ahsyo6Vat0Enzkc1bwOMUblFNYMdqnWEVMB7VKq8dKEgIEhywq9b2+SMjimxAZrQt0+UZq+UybJba2GRxWrFAqpzwaqW+BzV0NnFaKJzTkRTKB0qleO7janWtFwCprLVv9JpS0KhsPgdrdQrHk1fS54HNUL3saqRzHd1pKVinTudElwKlWYetYCT471YS56c03IzdE2hMDUM/wAzj0rPW4wetXVbKgmrhqZVIcpKGUDrUifMRtqurA/SrlpG0h/d9RWxzyY/BVeagYkvxVi4hlXG4VAindyKb0ITIL6XYijuaomY1BrVyBchQaz3u8Yya5Kk9T1KFO6ua3nGm+aSayhdg96UXPvUKodPsTSM+3vT1u+MZrKMwPem+cB3p+1D2BrmcHvUbzVlm6A70xrr3qZVRqgHiUrcaNOjDPFeJk/fA7E16v4hvAulTnOMivI4znc2OpNZc3MzTl5UNc1Wk5GKnfrULCqsQyhcg8lThh0re0DUfNURSN84rHmQnoKqB3tp1lj6r1rOUTelUsejwyjjmrUZyQe1YOlXi3durocnuK24TkCsGjvTui7GwHerUEu3vWehxUwcY60Es27a82455rcsr/pzXFCbAzmtDT7hpJVXOBVRm0Y1KSaPQrO4LsPStiMhkHPNcvp0oCrzW3bTZ613U6lzxMRTsy5c28V5A0NyodGGMGvJvF3hSfSLhp7JS9mTkgD7teuRsG+9SyxpPG0cqBkYYwa0lBSRzQqODPnt1Vlyp571QuV3A13/AIw8Hy2Mkt7pql4DyyDtXDOyuT2fuD2rmcWjvhNSWhg3cPPSsqS3Bciujuo85NZMqYb3oTBogtYzHgAfMOlaIfcM9Paq8XBBPWrigMM9DTIMTW4leIt/FXmWr/8AHy2B0Nep6yCI2xXl2tZW6b6100Tlr7GcRyDTbz54wQOlSAgrSyx/uxkcGuk4Cbw+BLMUPat2W2D4VOGrm9Lm+x3av/D3rpJ5h5XnRtyaxq73R3UNtSjeIYNmTyCDXu3hSb7b4Zs5kbLAYrwK7kaWPLGvY/g7efafDzwFsmPtXNXjeNzuw8rSsdjDPs4frVlHVxxSvAkqZxzTFtip4PFeeeiOYhRmlilUn3pvkMT1qxbQKpGadwuixAHdgFHFdLpsKrF83JrIhAAGK1bSQha2pnPVdzDuPlmNWoeQMVUuDl+OasW5wAK3TOPoaFs+GANSaggMeR1qGEZ5FTSKzLgjIrREdTH3FX4qzHNtHWobpCr8Cq3mYHPSocmjXlUjSacP1qrcQxuDwKr+bjoajebA60Od0EY2ZQubUhiVNZ8xdTWnLKMHvWdcODWbZ0RKbu3OaqzPge9SzyAdKzbibqRWLZqkR3EmWqhMc5yKfNNVSSQmldlWIZlzVZ15q0TkVE61SApvEGOe5qTTibbUIpQeAetSMvPFKkeSOaYrnqVjJ5sSMOcgV0enHAFcn4UZpNOXeOa62ywAKDOSNuBqsrKB1qnbuBzV6J0bgitYs5ZominXIB6U98k/L0NIxhxjGKaynGUbiruZWEwy/N6V4/8AGKTzdZ0+Mc4J4r1x5mAIIxXjHxGlNx4sto152k1zVWd+Ejqbnh+P5E+ldlZLhRmuX0KPES+tdTbA4AHWs4mtd6mlEq8c1bTGKz03Ac1YjZq3izhlqXM/nTX5FRFmxkdaYZDg5NauWhhyu45jzimHGfU03qcioZpQiFjXO5GsVqYviyUSKkCnnuKwobYLj1q3dzefdO2cjtSIKFqd0NEOijwKsovFMDAKMU4SAdapMbVy1HUwPFU4nBq0pGK0iZSjYbcjcmSOax7y4KoVWtS5kIQ4rHnQSgnvRN2RVNXLdjLugUVZDc1j2MjKCvar6nv3qFM1cC8rVPG2aoK341chPFaKZjOJcjXNXIyQB6VRWTatOE/YVfOc7izVRwOlTpNgcmsfzyOppVuMnrVqojN02zYef5TzWSkwNwT2pstxiNuazIrjDMSaxnM0hTNl7gM2DVSSUK3FZ81wcEiq63G85zUOZuqRrG5x3qRLnOOaxnl705JjxS5yvZG19pzMoB71vn5Y19xXHWD+dqMSDnJrr7shSAD0FdVBtnDioqLsRPIRwKsWN1LHyrVnu53ZqxAflz2rsRxONy1carOJOTUsN40yMT2FY0z5kNW4n8uwdz6VM3ZDjTTdjl9Zuy+pMAelVJLvtmqNxclryVj0z1qCSUk+1eTUn7x9DQo2ijR+18daT7YfWsl5OetMMpxWbbOjkRvLd8cmkN0T3rCW4I704XJPGaXMxciNn7R3zR9prH873qvPqAjB7kUrtidojfF1+DAIFPLda5IoNvFXbtmuZmkf8BUBQjjtXRTRxVJXehReM5prINtXGTmmtHxWxmZrJzjtVa4jyp7VrmMA9Kq3C8HioZRT0e5exuhlv3bdRXb2U6yqGRs1wUybRVjTNXktJQhyU9axkjqpVO56IjevSopZsHCms221BZ1G05zV6KPcQScmszp5kWoQzYJrWsm29BVCEAKBirkJ2mlYhu50dlORtya37O4HGTXGW85XHNbFpc+9bQnY4K9K52EE2cc1dRwRzXOWlzkDJrVgmyK7YTPLq07F113AgqGU9VNed+NvBQuN99pA2zDlox/FXoIk456VIeRle/atGkzKEnFnzPMSsrwzKUmXgg1m3KENmvcfHfgiHWYHurICO9UZ4H3q8UvIZrSZ7W8QxzKcYPeuacLHbCopIpr1FW0OAKpx5WTBqwCCRUFMoax/qz6dq8u17/j7b616brDdu1eZ6+f9NYV1UThrsy+i1YLhoADTNmV6ZFP8v9zwOlbtnNFXIjEWGas28rbdjHimOrGEFeKWLpkjn1qJam8NCaQbo8V6D8DLoLqVxak8P0FefrypK810PwuuTa+MLcZwHJrOavBo66MrSR9BJkFh6U9etNYYnYdiAaccDpXks9dK6EJp8Wc1Eck4FTKMAUA0XIW4wa04HAXiseE1fhY7a1i7GM4kFxHuXcvWkhftVx4toINU2TaSa6bHEtUaEDhRVtZVwM1lwuO9Wl54zxVpkyiLdBXBrHnjw3FaM6nBwazZ3ZW5NTIuCsMZTjiq8iNipjMB1qKSdSvBrM1SKUwIB5rOuAfWrtxKOeazrmUDvUNmyRn3GfWs25JANXriXNZly/NQ0aIpSyAVRnudvep7hWZuKpSQljiiwXAXvNTLcAjkUQ2QxkipjajHTirSJbIfPXOKnhlUyIo6k1H9mGeBVnTrUSahCAO/SnYm56Ro6eRYxgDHFbFrNjvWbANsKr6CpUbb1pMo34LgY61ft7le5rmEm96uQSn1qeYlwTOnFxEe9SLcL/ernlkPrUomI70c5m6SNmWQbWb0FePakn2/xjLIvzKhr0TVNQ+y6ZNIx6CuD8MoZ55blxku1S3dnVRjyq51mmw7FHFbsCtt+Wsy2AC8mtCKYLgZq1FGVV3LPmOgqVJnOOKhWdTwRUqXKKwwKehytMeZ2U8imtIGHB606WZZeOlVHj2tw3FS2HKTiQgYFZmu3Pk25APJq0zfMD3rmdfut90IweB1qWzenC5FDyPc1YOBjBrNE2MbTRJd7RyaVzrUC+023vQsm7oayUnaU1pWowB60XHypF+AEAHPNXFJqoh4GKmRsda2jIxmrkkwzGax522q3rWu7DYawb6QAnFKbCmtRbM+vWtBT0rMtugNXlbp2rO5tJFgHBzVhJcVVQnGaTdg1SkZOJoCWnrMAc1REnFG/NVzEchekk3DINME5AqluYHrSF8UuYfIW5rkmJgay4p8s2DmpJGJU1QtmAdgTUtjUUi9JMdhqC1lJPFErDYeais+uaRaaLrOcYoWQ4qMnJppYAHmmhtm54WHmaqjdlrpb6UFziue8ErkzzHt0rUuXzKcV6WHXunkYqXNMN53DmrytiHIrMQ5kArQlO2LArpRzMqk5c1LrMpt9DZuhxUMXXPvVbxxKItFVAcZrOs7RLoq80cMshZd2eSTTi5PeqImVUXtQbgY614zV2fRRkoqxZdsA81HvzVR7pB1aqz3oz8ppqIOqjS3gHGeaaZ1XqayXunbpUJkcnk1XIZSrGlNfbchapNMZASx5qGQkjpTEHbvTUDmnUcifrz1oGDwaYMjr0qZVB6VS0MxjLzxUZXmrBWmlRmruMqunFVJk9q02AqvImRxSbKMWaPGcis+dDzxW9NFxVCaHqcVJSJfDt6Ip/JnOFPSu7tlwgxyDXmjxc5Xgius8Nav5iC3nOHHAJ71nJG8JdDq1OKmQ1SV+OtWEbioNC5G+KuwTFelZak1PG+KZL1Ojs7rkc1uWlzkDmuNt5cMMVtWdyeM1vCdjjrUbnWQy5FWo5Aoz1FYVtccda04pAw5NdUJ3PNnCxd3BhuU8+lcX8Q/B0PiOyaa1AjvoxlWA+9XVGQAcGnwXKMeuDTdmZq8dT5UuIrnTr57PUIzHcIcc96kzivoLxx4MsvE1mWKKl2g+SQCvBdb0bUPD94bbUYmC5+WTsawlGx1QqKRjas26MNXm2uAG9Y9RXpGsYFkxHpXmV2xlmYnrmt6JzVyOPhCasWf7yNhUar+7NLZkruraWphEtIoELKRUSwAjAq7HD5tu3rVJGKnaegqLm9hsZMUgRhwat6NL9j8QWs4OAGFJMqyxggciqdw5j2MeGBBFFrqxpF2Z9RJIHjgkB4dR/KpT0rB8H3wvvC1lNu3NjBNbQccV5M42ke1SfNFMU9eKerGo896CwHSpNC1CxGKvQP8tZUb8irsMny00yJI2bnDHC1Xkh+UnvTTPz70hn4xXfueYotEJOzrUiTY71FK4INU3lweDUXsactzTaXd3qpcKGqsJyD1oM+TyaTlcajYgliPJzVORG7Grsz8VVdqls0RnzRk59apTRkjmtCZuTVCd+cVNykyhNFWdPEc1qyHIqtIo5NSVzGTKmO1RpDls44q7KozTOAOKpITYgQAYpkoCkcU9mCjNUp5STgc1aIbJCRmrvh9fM1Ne4FZOW961fC+RqBNA0d8GwAKdnIqvuJPSgyEVLNkiQvzgGp45WXGKzXkO761JHNjArNoqxsxXBqws+axkmp32jaevSp1DlKHjvUW+yxWiH55DyBUuiReRbRqBziubnlOqeIC/WOM8V1VsdigDpVJWNLWVjZilwvvT/PA71nCXA60xp/egxcbmqL0L/FzSNfehrH8wE9aejcgipbFyI2or8np1qzHKzc561jREntWjbnAqFInkJ7q4EMDMeOK4e5ujLdO5PetDxXqSxgRI2D6Zripb9mbEfJPem2bwjY3JLxV780sJadgT0rMs4GkYPIc+1bcICqNvShGpbt4wnSrsb4xVGNuOKsIDimJu5oJIAPepVkGapLnA9amQ4p3IaLLyDac1zl7JmfFbUrjyzXOytuvCKGwprU1Lc/KKsqc1TibAGKtI4xzQVMlDEdKcrc1HuFIXUdDzTILG+k8zFVw+SOaaWAPWi4ifzOaRpM1WaTHQ1E01MC2z5BrNMm2c4qUzZGKzr2QA7iQMe9NIlmhLPleKW2k469axHvoguPMH505NTt0HMg/OnYi50Hm+lQzy4Q88mufl162UnEnNULrxAJZkSHncQKFEJSsj2Twknl6H5jcFqdM/wA/FT6ZH9m8M2wPVlzVORjnnrXq0VaJ49SV5MntPmlFX7xsRgVR09SZBU1+x8wKOlbGTY635dB61yfxTv8AymggU8mutssmdcc4rzT4jzm48RFM5Edc+I2OjD/Fc55p3cCm739TSqMU8LXncp6bmyLBPU0vl8ZFSkZ7UgBzVWIbY1PTFPCU/aCPl60oBoENZPao9nNW1HrSFRSArAc08HHAqVkwRxSMmcYpWGN69aXIHWk2kUoX1oGIcVEwFTYx9Ka2KYFGdapSrzz2rUkUMKpyx0DuZUyc5A4qAu0TB0OGXoavTLiqcgwaVi0zs9B1Nb21Csw8xeorZgk5HevMbW6azuRLETtzyK7vT71bmFZEIyetZSVjaMrm+nJGKmHHas+KToR0q5G4apGWI2wcmrsE+MZNZqsBRNceWuR17UXDludPbXe3BLcVp2d9vYLmuHsp5ZnAOdlb1vMIADWsJswq0UdYZQADmp1jDRFh96ufs73zsc8Ctu0lUoRXXCVzzqlOw2PUhE+xzTtY0nT/ABDYNBdxq4I4buKx9SGJTgYz3pLW8kgIwTiqZDp6XR4R8VPDN34UimDKZLR/uSAdK8YVd6s3qetfdOp2en+J9Mk0/VI1eOQY57V8rfFb4dXvgm7kkgVptMkOVkA+7VQsYVL9Tz4ghM+tNgyScGnRnfHxzT7dDngVqY9TRsZCEIPSmXEauxZafbrkEUsMW+QqTxWV9TqjsMgUlgBWfrI/eALya05AbYF+wrGMjXDOzcelXBakVHY9l+CmofafD9xascmHGB9a9ADZX3rxP4IX/keIZLR2ws39K9rIwWHcGuHFwtM9XBVOeA7OBSFuOKY7YFN31yncTRP81W4m4rORuc1aicAc0CLLXGGAFSLNkVTuMq2RQjcV1XOGxbeQkVWlJB9qQvjrTJJARUtgkQySEGojcc8mpWAaq0kfNRdlpD2m3d6iaQ+tRFSvNRM5o5irD5nqlKc0+VieKqvnPXmpuOw2VgBVGabGcVNOCaqFOcmqQrER3yHnpQcKME0+Rwi1SkLSMAO9WiWJNLubatCRd+tSxW+Oe9SFcfWrRDZAy8dK0PDYxemqEnHXrVrw4xOokCm0OD1O1U881IUG3NMjGWFOlJ2bR1NSdPQouHklKoCavW2lXMoHBArW0jTlCh2HJroYYSq4UfStY0rmEq3KcZdaXdwR78EqKwdQvjDZys3D9K9RulIiYMMgjpXkXiNDJq32dB8ueRWVSCizajLn1JfDVsVi8xvvvzXRocVW0238uFQFxgVYm+QZqehrIezcVCXGeaqPcHJANNWQmoaZJfQ5PFWYuCKzY3OatRyd+1ZMXKasTDOKTULxNOspJ5G5xwKht36H8q2LLQItRlWa+G5B0ShK7Jl7queTyrqWtXLSQ28jBjxWpZ+FtXVd7WR/OvdbCxtraNUhhRVHtWmkSkfdGPpXTGjdanLLFOJ4EbW7tD/pFuy+9WIWVwADz6V7hd6bBPEVkiUg+1cB4o8IiPdc6eNpHJUd6UqTiaU8Wp6M5ZAARzVtOlZ0LEMVbhl7VaEmKxOtO5bLYHvSiTA681R87NJ53vSKLs8mIWJ4Fc8j5uWbPeptTv0jTZvANZSajawnLSAnvTsyeZI6GJ8gc1P5mBXOJr9op+9TZfE1uPujNVyslzR03nYpGkJ7Vxs/i3b/AKuOqMniu6ZsRpgU+Ri9ojvhIfpTGlVfvOB+NeeS65qEnIYgVVlvbyTlpDT5CHUR6JLf26ctKKy7rxJZwZG/JFcM7Stne7Gq0sY9cmqUSXM6e98XE7hAn45rCvNYu7o8yFR6VnFO1PjQfhWiSIchQ07kkyNUio5OS7Z+tTRpVlIc4wKWhPMRW0BPXJNbOiWRn1e1jxnLCmWdsSR8tdj4A0wXPiaAgZCnJqoK7IqStE9d1GPyLC1gHG1elY0gJat3XXDThQPugCsVlO6vSirI8q/UuacvGaiuTulNWrVSsJNVyuWY1ZNyxpowHc/wg15Frp+063dSjkZr12Zhb6PcSdDivH3JaaRz1ZjXDiZWO3CrUqbcGpFXipHAx701elcqZ3MURk0GLjpUseCcVMFHWmSVEiOKkVKsRpk4p5jx2pCK23FJg+lWinHSm7KCiIrnHFJs9qm2YPNLtoGVytJt9qsFfmpjDFMCuR7VEy5q136UxkyOKLDKjR46VXlTrV9kNQPHTsBkzx81QnTA5HNbcqZFZ9zH14pWKMhh1HrV3Rb9rK4Cuf3R/SopI+9QFecGoauWnY9ItpQyoyHKmrqSg/T1rhdB1RoCIZj8nauqjnDLlTkHpWLVjZO5qNOqjJ6VDCftM2P4RVCSQsMA1btGMSg9zSK2OhtwkaYGKJHaVgErJFy0jBVNbVoFWMc5NUnYxkXrPMSAVr2twVxzWIsoHerME+Oa2hKxzTjcu3kgY9earDNRzS7zwafG3y81uncxasSJK0bAg4rTuFsPEGmy6ZqsayQyrt5rJYZ6UzJU5BwRVp2MZQUj5x+KPw5vPBGqSSQI02lSHKyAdK4iIBpPk6Gvsye4t9QsJNP1eFZ7WQYO7tXz98SPh03hu4e/0nM2luc4A+5V81zllSaZ59bZFyAehq0FCSsegFU+ZJ0ZDmrGsXAt7U/3mFJK7LvyoytU1AyHyU5HrVaFSA1UYiWlyTyTWkflBA7iuhKxzSldFnwVfHT/ABXaTg4AbB/GvpGaUFlcdGUH9K+V7F/L1OJs9HH86+obFhPo1pJ1LLXHjVsz0ctluh0koI4pgY0146iYlTXAj2S4p6VOjHHNZYkcdBUguWHWhoLG5KM1B0qR2xzUO85zW1zksDNk01uRSM/NM8wDvUthYfTJMZqNph61C8/51DYWHSEYqnIQDSvKzHFQOHajUoZK6jvVOe4x05NWHiP8VQPAKVhlGR3Y9OKTcAMmpZvk4NRRRNI/TitEiGyAqZTx0qWOEVeFuFXpTGVUHWtEjNyItgUc1BMwAJpt3dpAhLsMVz1xqM105S1UketWiGy3f3axjJYUnhe/L6woAIUnrVOLSpJGD3DEn0rQhhW2njdRtKmnJDhLU9Lg+YirlrB592oC5Ws/TZVlgjdTniuo0GAEM5GTWUXqdcn7ppWUIUAdq1I4xj3qnbEbyK0Is55/Cu2LVjgnuU9RULAx9Aa8khj+2a/cS9VBr1HxZcC10eeQnkDArzrw3ENrSt1Y5rkrv3j0MMrRubSR7ExWbdl3bZH1NaspONqcmpLKw53uOaqnC45ysZtppqlMyD5jU50pSPkbBrfEAwABR5GBxXT7JJHP7U5K5spoMnqKoteCFwHOK7G4hIBBGRXG3Vp9r1kRIMgHmuGvBReh2UfeVzoPD8TXkqyMMR9q9AsE2oAOgrE0SyEESIBgAV0MAxxU0l1MMRLoX4iKvwckVnRnFW4H2kGuyDPMqJmiy/JVCeMFWDDg1Z88FcZqrdNwcdaqo00YU00zyjxlpw07VfMUYjlrnpJ+eDXafFaWODS453/hrxm/8Ss4KW6ZPrXA46ns0p+7qdNcX0VvzJIAKw7/AMTbQUt+W9a5iSeaeTMjk+1IqnPAqlAJVLk8txcXcnmSsfpTkX1zRGD0xUqo2elXoZttiDHpSHrU6xEnpxSmA56VV0JsgEYJ6U9YQOcVN5belSop44oFcq7OwFIVx9atlSO1QS5qWJlVxgGqrg7qtOCaQREnpSEVxET2qdIOnFTxx4YZFWokycU7jIYYMkcVfgt8gcVJDCGPtWvZ2ysoOKTYBYWZ6kYr0D4Yafi+muCOFrmraAKnAr0jwJai30lpSMF60o6yMMRK0S5qSlp2I5qgFJfAFasy73Y0yC23PnFenE824wAra471Aq/MM1tXVoUgXjmqCRAyAYqrk8xQ8Ut5Ph9wDgsK8tMe3PrXpnjU/uIoB0NcNc2ZHKivLxEryPSw2iMdkyaQR1O67Wx3oGKxR1tkYSpkXkUgHtUyAVRJKsQGD0p2zmljbjFSUgIWQAU0pipmGaGFAyBkyRim7Sp5FWFHNBXJ5pjKzD2ppTP1q3szTdmKYymyZGKaU9BVxo+9Mwc8jIpgUyp9KY8eR0q6YwelRMmKAMyaLrVCaLPatmVeaozoaTKMS4jx06VQdO9bNwgNZsyYJqWUVOR04Nbuk37jEZP0rEcGpLRzFIGAyAalq5SlY7KGfLnJ5qT7TI7bVBoS0+0abHfW3IH31FTWpTblcE1m0aqVzQsFAwWPNa0MrAY7VkwnoavxNSFLUvrISealEhHHaqaGplb1qkzJxLaPnip434qirDIwamjfHFaxlYxlEvLJxSOQRUG7ilLdK3UrmLiRyMQ3TK0heGSF4LhRLbSDDIac5yMVA6beg4NUhSjc8X8f+ApdCvH1LSAZbBiWKgfcryXWbtrm4J5AHY19hxSAIySKHhbhlIry/wCInwkg1VX1Dw2Qk55aH1rem0cVeDtofP0YO9dvetGbPy8dRT9R0XUtFujDqNq8bKeuM0y4uVkCgI3A9K2bOJRkZsIY30YA53D+dfUOgts0KyRvvbea8L8BeF7vWNZimaFhaIcliMV7nJE8e2OH7iDArkxfvJI9TL4uOrLLsM0zjPNVC0wOCpqZA5HIrgSPYTQ52GenFOVdwzikVcnkVMvyjGKTQ72NBsGonXinbgDzTc5qjmuRGLNMMHpVjFOAOaTQmzPkgOKj+znvWp5eTTWVR1pWBMoCECmOij61Zk4zjmqdzKFQnvQUV7kqDWdPNgELTp5i5Ipbe3zyaYmytFA0zAtyK0orcRrwOKlWMJ0HNLK4VfpWkUYtlW4ZVXmuY1fVVhbbGcsewqzrmotnyLf5pDxgVHpegHIluuZDzg1SJMe10+61OUSXBKxdl9a37bTo7dQI1HHWtiO3EYAAAAokQelaJEsyZIwo6ZqlMu/jFasyVWliHWm9ioqxf8OamLdhBOcDsa9I0O6RVGGGG715CV3Hn73atOw1e5ssfMWQdqxcbHQpXVmezeWSd8ZyDV2BnAwwNeZ6f44WIfvB0rWPxHs44SSu5uwqozaM5U77EvxJuyLNLdW+aTtWBpjrDbqB1xWBq/iOTXdWErDbEp+UVp282VAHSsKkrs7KWkTqtBg+1XG5+QK3pIghwBxWb4MQyIxAzW7dQuCcqa7qC0ucFep71ikE5p/lk9qkWGQnIU1KsbgcqcVs2RGSMHxFcpY2DuTh8fKPWsXwjaGQG5lHzOc803xUl1qOrRQJG3kqea6nRdKlESBV2riuCqnJno06kYR1NO2wqj1q2kgHei30tzwzAVbTSsfx0RpyOSpWgyHzwB1pRd7R1qc6ZgctVS6tUi+81bKEkYe0gyeG7LuOeKna5BOM5FYqtEhJ38Vftnt5x8rgEU+VidtzgPjaZm0eJLeNpA3UAV4vHZXRHFrJz3wa+q7u2hlQGUK6+hqm1raKvFvGfwFCo6i9q0j5mTTb1iNtq/5VZj0fUjjbaPX0NII0PyWiY+lM891+7Zr+VaexRPtzwSPRdVP/AC6PViPQ9U/itXAr3Zbycf8ALouPoKk+2P8AxW6j8BT9ghfWWeGLomof8+7/AJVKmhakx/492/KvbRdjOTEv5Cplv0XBMafkKPYITxDPER4d1M9LZvypzeG9VVdxtXFe8Wl+ryL+7TH0Fas17bquGROnoKr2MSPrEux80SaJqna1c+9VpfD+sNyLR6+i59RtEJwiEfSqEuuwRtxApH0rN04mqqy7Hz3/AMI/rQ/5cn+tKukashw9k/1r6NtdRFwAVt12n2rQhjWTkwJj02imqCexEsS47nzKNMvgfmtJPyq5badPkb4HH4GvpKUW6DDW8ef90VWu7aFrcvHbIfoKf1Yn64eDLZhRyjflV60jC4yCPwruL61leU7LUAVQexuQeLYfnUPCstYpMzYI1IXg8mvVdEtxBokQxjIrhrC0neZFkhxzXpSRBLKNMYwK0pYdwOfEV1IzmTk1NZxneMCpTF7Va00KJhmutI5HIS8LEBW4FVBbrvBFbOo7GAC9azhESpI64pOJKZxvilXkvRt5Va5+4Hy4PFaOtpqEd7IY8uhPFZDyXJfEsZya4qtFt3PTpVEkZtxACxI6VXKY4ArZMJIztqt9kLvgcGsfYyR0KojPCUoFdBb+HLq4X5TgGlbwhfE/K1HsZD9tEwVNSoavz+GNRhHTNV/7Lvk+9EaTpSRSqxZHmlAzUi2VznlOak+x3KnmI4qeRlc8SAD0pMZqylpcHpC2ajeKaI/vY2X6ijkkP2ke5CRShc9eKUtzjFKDRZopSTIydpx1pAm4EjipdgYcdaCuOBSGVipBpGTIqxspki4OKLgUZIu+OKpTx8HNajAharzJkdKdyjAuIsms+4h5rfuIxjis6aPrSYzEkj55FRLndir1xHVR1OeKkZ2PgXUhFKYJT+5fgg1p63p50+4E0PNu/PHauI0uUwzKenPWvSdLu0v7PyLjBUjvUsSlZmXBLnGPu1eikx9Kz7u2fT7goeYv4TUsTnHtWRqnc1Y5RUwfNZiP0xVmOTP1pgy4rEMDmraSCs5WzU8bgVaZEkXN4J608v3FU93p1oLkGrU7GfKWd+TUscitwaomTI96bC5D5JrVTIcC5PE2SV79qg8ySMjaSDUv2oM4Udac2CeRzWil2MnHuUr62tNUiKalbJKPpisR/CPh5G3R6coP1rqdo64qCbAGMc1TkyORGXDaRQRCK3jWOMdFApzWy4wo+tXNwB5FQySY6VnJm0FbYrtAAuNvNMEQ9OKstINtRhxzmsZG8bkRjUdqTYPSnMeeOlJmoZpdkTtu4FSIeOaqK2TU6k0jIsr1pSwFQl+OOtRtITVXJZYaTiqks2T9KbI5A61WlfFQ2NIZNMQT6Vn3MpdttTTSdap5yxNQtTQfHGAcnmrsY6YqtACzcCtGKLC8itYoxkyFjkZ9KxtWu2yIYOZDxxWjqk4iQqnLnoKNI0vJ86flj+laIzvYpaLoflt58/zSnnmtt4dq9Kuldg46CoSN5rRIzcrlNo/lqrIB0rRmGBgVWMXOMdaoa1M+WLPOKqSrnjFakq4zVR09KZpYztm3tTSuTwKutEfSkMWBkCiw0ZzxgckVWeMAdK0Zk4NVHUHpUNI1Vyoh8twRxXT6fMJYBtPSualSktdQaykDE/LnpXPOOprGWh798N40+zEtiuvvUXb8qjJ6V5f8PtaS4tj5D9q7CDVpXmw3OK9LDr3TxcW3z3RfXzFJwtKZpOhQU77chUZGDT0mRuTjFdHKjk9pIzp4PNfOwA+uKfHDJHja1Xt8ZbPFPBQ9DSdKJbxEnoUvKmY/fOalj82MgliauIoPSjZz04p8iRPO2QvcSMuMHNR3ASWPBB3Vb2ikKZPTihxQlNmQlhEc7881CNLCOSjkCtwxjBpuwVPs0aqszn7mC7LYRiFpIRcQ8uCa6EqMY4pvlKT2pezH7cwZb6YHITmpINTnDKPK4+lbS2sIHIGakWCFcEAZq1Ah1itdiYWnmxxgnHSsdJbqViHh4rp/MGwLkY9KZgdQBV8hl7RnOz20qJvaP5ay7iRgBtQ12c2XXbxiqbWcbDG0VEoGkapy0N3LEeMiibUDkmQmujbTo2421FJpELdUqeRlqsjmxqUA+8TT4761ZgTz+FbDaBbnqlKNAt/4UrJ0WbrExsLZ6lAiqFcD2xWrB4ht0G3jNZ/9iRBcAUw6GvY1pGDRhOcZGz9otrj5y4zU0F3Cp2gjFYY08phQTU0Fp5TA5JrRXMXYt6lCJ2JiYIKzfsUm7mYYq9do0qYTIrPNlO3RyKbuCsW7Gz2XCMXBx7V0rTxlVDdq5yzgliYF2zWmjDIJp2ZEjSEkGOantVtycggGs/fCVwRzTk8rHXFCRmakqQvn5hVdvJjU5aq6okhxnirv2O2IG85/GqEY0tnZy5O4ZNZs2k2zNwy11E1jZOu0HFZlxoynmKXFJo0jOxhSaBHKCA4ANVh4QBbcJhitWewuYgdkhOKrGG/zhXNS4mntGXLLTXskxkMPrVrDOMeUeKh07T7uV18+UgV0qWvkWxwQWA9KaRnKZyrA+Z86YqrcSQKu0qM1fvJbhpmUJwe+KwL83IkwEOPpWczak79TOubeVrjfBwPSr0M8sUeHRT61Qka7z8qn8qgb7aTgg1g/Q7NLbnS6df2yzB51UH6VrznStTCrIEArz0x3jZBBpy295kBSwqk/IzlC/U7O98OaO6fu2UMe+awtR8MW0EJkSUDFUI4bzI3SMD9akkS5K4kYlfrQ0n0CLlHqZLWkQJ+fgd6Z9iEh/dvk1oP5CqUI5Peoo/JjcFTisnTRuqskUf7PuCcKtMl0u8HIjJrbWUycI+01btLqW3I3yBl9MU/ZIPayOMmtbhAS0TD8KqSBlOGUj8K9RTVdPcYnRfyqOZdEuVOVXJpOgVHEtbnlE+0jHSsyZRk4Nek33h+ymcmIgL2rJm8LW5yN1S6DNY4ldTz2dRntVB1+avQp/B9q/AlIaqT+Bg2fLuf0rN0GX7eJxsOQwx1rp9GuSAOcCnP4JvozmJ9wHtTYNF1Ozf54SVHU1k6Ui/axZ1ZMd7aeVKPmxwawbhHtJDHJ07VdspG4Dgqw9avXdsl9akHiQdDWEk1uaRkuhkRTcc81YSXPSs47oJDHIMEdKlV8EVJutTVSQ496lSQms+JwetWVfpjmqTE0X0fA96cZBt5qoj8c1HM7HCr0NMjlLEZLy8dKmlfAwKijZYYeetFuDK2TyKqLBos2iEDcauKMrk9ajjXjFS5xwK6ImExjv2FRbSx5qUfez3qQgVpcyaKU0eORVdgMH1rQkTIqlNC2Dg1Ei4lGRsHrULSYNOl4Y1VmfiueTOuCuW0kBFPHNUIJOetWlYkcVFxtWKatzUwk45qsDzThQYFgSD1pC4B61EOtNfik2NIV3qtM4HeiVwM5NZ88hc4SoZVgnmLHavNS29qz4PenWVsSwZhW3bQhR71UUZTkQW1qFXPeku5PKBwMmrcrbTjH41mS/wCk3WxfujrV3MmyOxszcXHnS9OwNbSqEXA6UQxiNABSMeTW0TOTGyHK4FNK7Vz60D71SBdxzWgitsOckU2VeOlXSnHSoJV4plRMuWPLU3yeOlW2xuxRtxTNSiYcVBImAeK0ytQSIM9KVykY8qcHNV5I+la00fWqbrUNmiMqdAM5FZBj+13O0fdrY1eQRQNngnpUejWxWEyMOWqWrik7HX/DSEWrTbzwK7gTLAfMz1Ncf4dUW1kzdGfpVm5u5GvYoQeAea6qcrI8+rDmZ199qYgijPd607aQtbq5OMiuOuJluNUt4B0HUV3KwAwKi9MVtznNKCRHCSx4araK4Gd1UBbOkoCk4q5dloIOeDT5zPlRYjdlXJNOFwe/SorQebbdcmpY4PlJ9Kn2g+UcJzQZ8dazvtBSbaw4Bq208WOTQqjH7MtCcFeKYXB5BpbfymjODmmuqEGq52LlImuY16tTPt0OfvCqlzFDk5bmqUlvCeRJg0+YfIjcW4jf+OpVKnkPXPiNAOJacA6j5ZeKtSIcUbp2g/eFM84A/erBLvnBlpMSHpJmq5hchvGYZ4amm5A/irH8mYrw2T9apTTSxthiRilcfIdL9sA4pxuh3GAa5eOdiy5Jxmt7XLmGOyh8sfNjmncjl1LX2hT3p63CD+IVyo1LjnNKuoAnoaXOV7I6sXSDuKX7XH6iuWF8D3NO+2qOSafML2Z04uYz6UvnRmuUGoehqxBfhu9HOHsTpPMTPNO3pWA14AM5pov+eGo5x+xZ0O5cdacrJ61k28xkwc1bXb3bk1SkZyg0Xg65qRXTHWqDBegapkiG0ENmi5PKW0kCng1J547tVQRHPWobgbf4qLi5C8zo3O+pVlXA+esZIy/R6PJfs360cwcjNgyIxwWFTQrCzAFhWA0EvZv1p8UM5PD/AK0uYORnVRJGMbWFXUKEAbga5BYboYIf9asQpd7xiTJp8xLgzqHgjIPyis2exhdskLVhXmW1O8/NisV5LgOfmodmEU0Ty6bD6Cqr6bFnoKiklnDctURmnzkMaWhfvEjaXHz0qNtLUDjGaXzp+5NIbiXtRoO8iF9NGPT3qB9K3DBbiromkI5pPNkHanoHNIym8PRMeTyaQ+G4MjNa3nPmkM75FLlQ/aSMpfDkS9DQfD0ZHLVr+c+M4oEz5o5UP2kjFbwzEw60g8Mxj+I1u+c3pSee2RxTshe0kZSaCEHDHFObRkKkZ5rVE7EdKY0rdhTSQueRjvoEZ70q6Ei8g81ql5CKbvf6UWQc0ipHpgUU42SAYYA1YLOR96mPG5Ugmk1EfPM53X9Lge3Z41CuvcVyUU5jJHWu11pmgs5S7fLivO95Bb3NeZikr6HqYWUrak+oxLcR7xw4rIikw21uorTM3y4zWfcou4sh59K4nE9CEyxG9WY5AR15rKWTOPWrUL5GajY3TTNAOMcmhZsGqLzbRkmo7YvPIPSmOxrRlp3GPu1qwKEUACqFuAiirIkI6VpEhotb8Gn78g+tUfMyetSLJ61pzGTiWkzjmpV6VXjk7dqeJBuxVKRDiS5A4qKRc/SpBgil21e5Gxi30OQccGsK6ZkfBrrbqMEE1z2o24OcVjUidFKRnpNgjFaET5WsCRjDJ83FaFvcDZ1zWJ0S1HjPepFNR7h0oJwKZyEu4Cq88uM01m44qBsseuallIhlkaQ4FSW8OWGadsC81NanLDFJIlyNK2iCr0q6BtXiq8Jwopt3chIjW1jF6lPUrol/Lj++asWEIijGep61l2IMt00z8jtW4mCvFCRL2JWPy8U1vlWlQZqKRsnitYmYRqSxJqdRzTY1IUU/FVcLAfSoJ8BeKmYHtVabJOBRcuKIQmeaVk44qdE4oKgUXLKpWonXJq2wphQYz3pNlIzplzmqzREjgc1ovHuOMcVHfKILZz0IFTcu5xOsZutTjt09ea6O1tdiJGo59KyPDtubrU5blhnB4rttKaC2uw9yuVqoIzmxJHS2SOIdaiiXdeiZjxXTSHQ7whnG00Npmlzg+XcBQelbaHPqYOlyhtdEjNxmvSYp1KLg8Ada4+Hw1b+aGiuVyOldLa2kqRBN24VcTCoy5JdBTuByarXV01zGFJzUU9pMTwab9nlUZAzVmV0XbSdoYsVOuoY4zWZulQYKmoHmkB5Q1DKVjdt/LnbPGTV2LSFlbJbg1zUF2ykYBzWpb6lIO557UrlNXOhTTooUwG5qHUYhDbHyxk1Sj1MMRvzUWraovkYj5NXzGXK7mHPZzyyljJgelRGyYD5pao3OpTZOCcGqbX8h7mmmacuhent3U8S8VCxkVcCTmsye8fnLGoPtLHkMa0TIaRtRK+cl6UtIG+V6xlum/vU4XJ3fep3FY6KzumhOXkyPSo7+/SWTjFYvns3egfXNCYWL4ucuBV6SUvGu85x2rIiwcVd/5ZVtFaGL3EmuYY85AqJLtXb5V/GqjxBnyelSArEuRUtGlzQVgcZ4rqbDQrHU9LLRSATgc1wT3BY4HSruk6vPYuTGxAPUVSWhnJsNQUWFy0LclTimW824gDvT70/bpzKe9FvEIjzzS5CvaGiu3YN5xTQkbONrc1RuHLDA4qO2EnnpjJ5p8ovaM621i2xjnrUZhlkmADHBNXLZD5KKR2qTyyvPWhIhyZsWnhzzIFczckVWn0q7glKoxKDvViw1SWJAueB2qY6m3Vh1p2RkmzLjEqSEOeax9VkuPMIRua2rmYvJurHu5P8ASMHp6VLRpFk2g6dd6gSDKUWtC+8O38K7oZSwFV9OvZLV1aE/hXVQauHg/eD5sUcpMpSPO7me/tmKNnIqumpahuwu459q6K923N6WwME9K1bCygDISoqeUrnsczHcasUDCNuakt7vVBIAyMK9JSKJYwAq4x6VCqQmThVz9KfIT7U5W51C/itNzKcYrG/te6ZT8pP4V32qLELYhlGDWZp0dlGp3qoNHICmcjb6rcTTeXtOT7VPPfXMLANGT+FbF9LZwXO+BF4q7pl5ayNm4RR6GjkY/aI5R9YljGXjI/Cmx6yXzhD9cV2OqtpskWNqM1ZdqdNt0IKrmnyMOcwP7dKnaVNK2vjj5TV9206SVv3YFEqaaF+4uaOVlcyZDp11JfsfLHTrTbi9a2kZZAcioYdRitZfLtwBmnXF7C7HzQCTSsO41daUsVFTJqq8VmlbNiCpANXb0WkVgCmDIKQ9C893sg809O1UpNZA6Cqr3iyWqxqM+tU1QHtxUtsaijYt9Y3ybQOvSrUt+UYBhisvSxDBcpJJ0FaV7NbXM6EYxTuDjYVtQ2445NV5r+XgYxmtAmxWIEgEisvXZEitFlQYAqWwSVxNUuJoLXzQcUySW8/sb7SCayNW11ZNLCEc0yPxG02ifZimPes3M1VNmb4gvri5sRvbHtXPKSAO+a2dR/e6SWHUViwHMQFcNa7Z6FLRCu3HvVTcfM5qxICATVPnf0rM02Oe8Sau2nazFGh+RuoretLxZ4VeI5yK4PxQftfiJl6helaOkTy2jAEkp6USgVSqNM65WMrfNWpabUUAVl2cqyqGU8VdRqw2O5PmNWOTI61OrkisuN8d6sRS9s1akDRc30qMSwqEHIzT0Jp3IaLe/jigT461X3EComkYHmncixrRTgjGasq4YdawklI5qwlwQOtXGZMoF64OelZN6oINWWmz3qtKwbvVvUUVZnMaxF8pI61mQXWwEMcV0OooD2zXK38LCX5eAaxcToTOjjkDjINO3AismKSS3bDg49avpIWHHIpNHEmSMMjFNOF4oBpGGRipsXzDGYk4FWbUAEGq3l4GTT4pdlNENmm0oVetULh2nbaORTZJd4x0p1uOaq4i7ZwqiAd6uZ4wKpoxFTo2etUjJlhuI8ioYsk024k2pSW7ZGatBYtg80pYVDuqMuSaGyrFhnwKgB3Nmo5nIFEXSkWkWhwtMc0LnFRXDc8U7iEByaGOFNC8UyUksAOalstbElvHnn1rG8WzeXZkDvxXQQjavFcn4wYvNHGO56UriJ/C9qIrFWxy3WtiVMnGOKraaojtUX2q07cjNPmsIjdQSO1RyIQAFYg/WpZD82aYxyc0ucdkVRLcxP8AJKwA967vwdey3Ft+8Yse9cS65rqPBDYaRa3pTdznrwVro66R2HQ4qnc3ckXQ1blFZWoHtXYcCHNqbhc9aqya1g4KA1GwzET3rImP7w5FRI2ijft9YjZv9WM1cGrRZwYxmuWtWAapJJcNWMjVROqXVYD95Rimy6jZsPmArlfN75qGV9wPPNCkHKdO15prfeApqNpcpwMVw9yzA8MansJVUfOTmqUgcTrZrTSyM5Aqr9i01jgOAa5y6k3H5WOKiiRm6Oa2U7mLps6tdMsT0cU7+xrRjw4zXNKsi8hz+dSrLOPuuSKfMS4s3zosPRZAKRdFBPyzCsJrm5QclqVby4P3WOaakQ0zo4tAkbGJRWkPD84gzuBrkIdQvFYYkNdFLqcsWlBjNiT0rRTM3F3IJNGuVJxj86gbSrnuB+dZba1dFjiQmmHWbr/noaTmUos0zo9wQcDmom0u5XotVI9buwfv5pJtduox1qlUQOLNCK2uYuClDpcf3DWV/wAJLdY6Zpw8T3IP3BVe0JcGaQjn6FDV3SoZGu03xkVjxeJpz1jFdD4V1Z7+82GPAHejnQnBnRSAoRgdKkjffgEcmku7gK+NvNRJdgHpzTuZstBSCNopzoxXhTipILsKgJWra38RGSgzTuIyTuCn5TXO3vm/aThGx9K7sXMCW7Tug2isY+LNJDEPEue9S2ilcxLaeRAPlb8qtSalIV27W/KtEeKdFI/1aimSeKdCHJC4+lLmQWZnwzSs5JU/lWgl9IoAO7j2qe38VaCw+8oH0q5Fr+gyMMSL+VPmQmn2IF1acJjLY+lMGsujZw2a111LRXHEiUv2vRW/jQ0+ZEWfYxL7V3niw2ay2vGGcE12DNo8g4ZPzqGS10iT+JMfWnca9Dhp52aTIyRWhBIRGOtdB9h0YSZMiD8avQWulEfK6H8aLgcVLK24kk4qJmyevFdvLpOmOSRInPvVdtCsG+7KmPrRzAjiZSF5FUJp3GeSa7q48OWzA7Z1/Os+bwxDzidaTZaOOtyzXAbqKXUZDuGDiunXw4EbKzKcVXuPDbSNuLik2WmjkPNfJwxxUgu3IwzEiugPhmTOA4xTD4Zk5+YZrNovmRnQXqoOamW/BwKnbw5Ov3SKjXQboPSaZXMiyrGZcqeKEEgYDtVi30y5Ren61YWwnPJFIpWEiXIGTzUHihwNL2559KtrY3HQVR1nS7y4hCD+dRJjja5w2qNi1GDUFheb7fb0NdBN4W1CXK5GPqKqReC7+Jt29QPTIrCzOnmjYLX97p0yH0rGtwRke9djpXh5oA32y5VVPUcVn61p9laNmzmDnuMVFSGg4TVzAdcjGKqSLjcR2BrQkXAqjeZS1lb0FcxvJ6HnsKfadbuHPTNbnkLwMZrM0VN11K56k1uEAEGtGxwiJp85tZQjfcPet2J8++a5vUCGtpCv3l5FXvDF8uoWIKsPNThhWU4PdHTTqKLszeU4NSq2KrKxP4U8HvWNzruXo5BgVOknrWdE9WEY9qtMyki8rAmiVcrkVDGwx15qYOBVEFbeAcZp5mHFV7tepFZ5uCrYPSpvYtamx5tRM5xVFLkHvT/NB78VomRKIy7bINYV4m5+K2JzkVlzD5qoSJpiki4NVElaCT5/uVKJFIqKYb+D0qWchdWYHBByDUxOQCKxkYwnB+4a0IpcqDnIpDuWPMGMGkCgnNR8Mc5pyt2HSpYh4GTVmEYFQgqMetTbtqZPAoQmx5bPA61LGcDk1XtvnbParEpCRk1oiSC4l3SBB1q3H8o9zWZZHzrgsfu1qsRt4p3GI8mAcHmokck1VuJtrYB5qWFvl560rjJZH+YKetSqcLVAvunFWt4AGaodydXqGR/3mM0m/ioY8tKTSEi2T8tRQtvl9qbO5RaSzGBn1qGaGkhIHFchq4+0a6idgeldYD8n4VyUP77xA57A0XA6BVCIAPSnsNyZFNnOEHtTIZPlPNTcLDWNM3c0M+cioS2CalsqxY3etb/gl83brXLM/wAp5rZ8IXKQagvmNgMa2oy1Mqy909Gl6/Ws2+TIzW1JFvjDIMjtWbdwu3GK9Nao8i9mYUjEKQKypQd2a6KSwZugqGTSyR0pNGkZGBCT5gFMuGZXJ7Vs/wBksGzUV1p8hHC1nKJvGoZHnY601pM8Cr8elzTMF2YzVqbQTbx75HA9qSiNzRzsvNQqSDx0rYW2gMm1mq8ltYouWYGjlF7RHPxozkDBrXtrAsgwK0IBZKRjFacE9qDwRWkYkSqGENOm3DahINb/AIY8Ptc3q/aEwlX7e4DD92oNdBoMzRyEyDr2rSxjOpoJrXh2ySycxxAOBXn0lgBIwAwM16P4kv8AbZEAZz0rzySWRnOB1p2RjGTIv7PLdOtQ3lhN5WOo+tWS1yBkA1Wnu514Oadi+a5lGxlBIK1E1rIvUValvps1H5ssnBPWpaRabKw+X61HcF5BgDNa8OkvMhcmsa8822lZAOlToVchEbgcrTGDA/dNO+2yr1WnrfAn5kphcSMsO3Nd34BiISSU9a46OWKQA16F4Th8jSd/TdTjuTKWhcuZN0xzTFbkYFMnOXJoh5YVqc5q7sRCkV+KgnkwigGoUkO4UxFnxLdi30YgHG4V5m7Kzkk12nixg9vHHurlRZI3VhWE2dNNaFUIrKagkiXPetiKzhUffGac1jCR94Vndmtkc5JsQ8Eilhfnhj+dbcmk279XGafDo9vnHmAUajbRRjlKgfMfzqaKUk8uw/GtA6PBjAlFTweH42GfPFVqQ7FFpTt4kb86BJNtOJWx9a0ZtERF4lzVOXT5VXEbZqkRZGaZZmkOZG/OrsMkuPlmb86r/YLoHhc04Wl0q5KGhphZE7y3WPlnf86g+2Xqf8vD/nSFpEO1wRTg6H73ep1NFGJG2pXoOftLVG2r3w/5eGNLLFGx+U1Xe2B4BqeZlcsSZdcvl6Tmpl1++x/ryayjZyE/LzS/ZpF5wafOw5Eav/CQagP+WppR4hvt3MprFfKfepA/NHOyXBHRx+ILvHMhqxDrlwxwZK5gMKmjbHOeKrmFyI7O2u7qQAh81fjmuB1aue0iVtoyeK3lckcmp5mPlRKbqYfxYrlPE2uXqXIihlK1szT/ADkZrhtblMmpyd8VjWnyo0owTkK+taru+W4I96jOqam4+a6aq496WuNVpHd7GJILi5c5lmY/jUyFjySTVVck1ajUlaOeTIcEhJcsOOlZesybYRCTjfWqwO2uI8fa7FpOpWqyn1yKcIOT0IlNR3HW9usEpC96sTsEjyxwBXI3XjqxUhohuI7VzXiDxpcX8bQ248qM9TnrXRDDzb1Ini4RWht+KfFccCtBZHMvQtWF4Q8TzaVrCyyOTHIcOK5Qszklskmm5weTiu5UEo2PNlipufMj6gt54p4kmiYGNxkYqcH5gO1eZ/CrxCZ4G0y5b5h9wk16Qjdu9eRXp8k7H0OGxHtIJlkp0C9TSjK9ajilBPXkVYU7u+ayN+a4glx3qRZs9OaheMN7VRld4SeeKYXTNVmyOaz7uDIOKgj1IDhzzVr7Ssi9RVLUL2MWeV4X5BxUkV6COtWrtUdecc1hXNrIpLIeKqwnI2xOHXANQS44JNYiXjxOEOS3YCuw0TwpqGrW/nSZhU/dz3p3sRzHNLJg4PFSLJVc4bg9fWlG5cc5FQmcdyywEikHpUcbtC2H+6aVWz7U/wCVxhvzp2bHctxkEgryDViPk81lxO0LYHINXEk9M5qWmFy8QvWq08hkcIOhoBY9BUtuvzbmFFhF61QJGMVU1iby4ML1NWPPVBnPSsq53Xd4oH3M1VwNDS49luCe9S3E2xCR2p8eEUKKzdSlyQg6mmA6D99JuPSp5GCKaZbLsiFQ3EnzYU0IZPCP4qeznIxUMTDb71MgB5qgCR9qHNSWn3M9c1TupMuEXk1PC2yP3qWwHSnc/HIqa3OCB2qBeSTnrTIZMSHNS2WjVdgIWPoK5fSPm1OZ/etS/udts+D2rG0VisjO3c0rlHRXDArVKKXBIp8kgZDg1RL4PXNSwRYZyGzTTJUDvkZHSmF88UrFInL5FNFwYXVkOMGq5lAPJqvPKNvBrSGjM57Hs3hvUZJNIjkY7gRwalm1A7uaxfBrlvDsbHoRU9yeuK9emrxPGqq0jQku3Kbl5FZ76s8ZwwqfTD5gK9ai1OxbfkDirsKLGrrG7girceoCQAKnNUbXTc4ZxgV0llp0MMO8jNS0XzGb5jgFsAVWni+0DLtx9as61uYYgBrn7p7yFRtVqm1ityw2mx84P61G2mqSMH9axze3eTy2aljvLvrzUlWuayaWM9asxaWBj5qzbW7u2IGDWxALp0yaOYfKbOj20cMib24rqCkEjKY3ANcNBHcMfnbArTghlxxIaPaGcqTZ0WpW6SKqHBBqvceHY/LV4UB9ay8XAYYkJFbVhqc0KAS/MBVxncylTcSBLCNIyskX6Vhanp8ErEIuDXa/2xbsvzx1mXn2a6bMSYatLkRbOGfRAxJUVGdGdeQK7J9PlJ+ShdLuTk449Kk05jko0mt1KkcGue1G2me4ZvLzXeXVlcCXYy02XTJUQs0eaViozR5u1pLu5i4qCS0c9YzivQmtWyfkFMFqpY5QUtjVK5wMNjKZFwhxkV6pY25t9Ihj6MRzWfHZxll+Qda6C4QLHGo6AU0ROJjSRnNOtomZxirEqMDkCn2+5WBxWiZnyjLmFuB3psVu+4ZFTzSvu5FTRyAKWY0xKBxHjGSY3QRAcCsJYLxhwrYruNSSGScyuORTIGDYEcYIrmludVOOhxYtr0no1SrZ3pGDurtSSn3owKniRXGdoqCjjrXS7mT7zGr39lSJH945rpBHt5AFLt3c4p3M2zmLbS7iWbliFrZXRplYBJSFq6oKHgVOtw5GO9Mlotad4eSWPdK+TXP+Mof7GZPI5z1rorW8mQjaaq6rDHesGujnHrTTISZxS62yqBsq5b6+qjLIK1G0izfOMVWl0CFvuMPpWikOxlajrFtOCREAfWsF7nLEr0NdPJ4b3D5W5qjN4ZmQ/J81MpOxhGV88GnLM+etaTaNcRnlDUTWjpwyH8qhormIY52UYHNWo5pGH3CR9KW3jVD8yn8q0YbtUwFjrNjuZaWEtzJloyB60+XTI0+XOGrfa8ZoTsjArDnMryk8g04pibKElg4PycipbXTpZHAA4NW4BO30NbcEPkWTTKfnA6VdieYLGyS2j/eOCfSrD3MaDCnNc211NJIxOeaSS4ZccmptYq5fuLjBY+1cVLKZbqRiOprfvZTHZvIxrnbdcktnrXJiHodOHWtyyB8uaSpAMjHalEftXGkdbYxB8wq0hwvvUQTBzUsfPPaqIkxGyWUfia+f/ipqX27xROqnKR4Ar3fVbpLLTri5Y42Kea+YdVma71Cedjncx5r0sHDqeVi59Cp+NH0owTzQDg13nntjkznmg8tihZCD0pw5OaQrl3R76TTdRhuYiQymvfdOv11PT4by3OVYfNivnY9a9R+EepszSadKfkb7ua48VTUlzHqYCrZ8p6F5hCgoetRve3Ef3BUkq+W5U9BTQuee1eZZHuLYalzdy9M1MYbqXgnipLdtp5HFbNmyMBirUUyXKxzc2kzsCSTVBrO+gbKEsPSvREjRx0FMkskfoKv2aM/aHnou7mPiaM1JHcvM6xqhLNwBXZnSVkYIqAua3dF8O2tg4mmQNJ1we1ZytEpSuZnhDwbEjLfaog39VQ12d3fR2u1IgFA4wKjknJQknCjt6Vz91cGWZiDkVOstioxvueUKxOSgzj0qe1jmuW2wIWb2qPRLoWPgx7mdQZpeFJ+uK77wPYfYtKjmkUGWTkk16tPA33PAnjrbHLpouoMuTCVpP7HvM4YYA716VJOgBZwPyrz/AMWa+LFJXVgBg4FdH1OKMHjZM4/xHrS6JIVchnHasCP4jkNhbfce3Ncfrt9NqN9JI5LZPAqjBbP5yELg1nLDwEsVI9GT4m7Dtks//Hq0rf4kWZwJINoPXmvKr5cz8jmn2Cm5vYIAOGYVk6ETaOJkezHxto+xWlOzd9a1tL1/RLrBiuFB968r+J1raWK2UFoAHC/Nj6VwqSyJ912H0NCwsWi/rbR9RvdWzpuimRvxrPhi864LllI7c14Dp+pXikBbhxjtmrX/AAkurWr/ALq4bArN4QtYw+gJQyjC4x9aq+WSST1rxBPHWtDA88kfSrX/AAnWrxrln4pPCsr64j2bawHAqVN4HSvF0+IOqY5ORU8fxA1M+4qXhmX9bieuiNjNkjmpWVyQBXkafEPUATlMmon+JGognYuDU/VZMf1qKPZVDhCMVUJZGOf5149J8RNWcYziqreO9WOT5lV9Tkw+uxPY7wySRkDvUFoGiTBxmvIP+E71T/npU2l+M79r6IXEmYycEUng2lcFjYt2PYXuAqkE1XaVSp55pkEcc1tG5P3hkGpkhjXoMmuSUbOx2xldXRVE5XAANSIzSVaMcYGcc1GAAfSlyl3IDGc89ajni+X8astz0pky7kNUlYUndHr3gyyD+FYtn3sU+40yZgcA1S+FWrC40yS1c8x9q7pWRgRxzXq0ZLlPHrJ8xzul2Ri5brVu8iBjyR0rWMIxwKgng3DHWtGzJGLbtvOzpXWaWlu9usUgGawVstr5HFX7cmM4zSNOhoXelxKC8agisme1gcEOg/KtZLxgm1uVqrIVcHjk1LTKg7bnOz6ba54QVVewtRgYGa0rqBt5xnBqoYTu71nys6VZoiitbePJA5pZLgxjEacetSiMg09lAU5FWoDsYl9eTxqSDiqMOvXUbgZNat5bmQEAVjS6ayvnNS4I1jG5vW2vEgGQc1r2OqRTcHgmuOiVYfvnNWIbpY/u8UlZFOhc7pbq3UZdhTG1GFfuEEiuLF08h+8anR2GCSarmRl9VOygvnk5Xg0tzqc8AODXLw3s4wIx+NLNLdyHLGnzGbwxsQalNJPucVcvNRZ4im3rXNRXMkZxu5q2twZANxFHOgeFGiaYSY7E1pQQrIB/eNZbMC4xyatWczJcRlgQo6007jcOVGkbQpMny8VLPHIJMYzVi5voWZRGQSKgnuZGOVOKZi9SFgw4ZaWPJ6Co/Nbd8xzVuJkIFUhWKMzASjf0q9pkEUt1iU/u+2ar3jRblMhwBVe4v4ZE2W/DD0pcw/ZtrQm8Q6XEZP8ARSMdxWQLaWEYXpU5uJV6kkVC16xJ7mspas3pwaQzy5WPzHNSqky8KM5pEnaTgDk1q2GIcPLyBUqIT0Mt/tUA3yIQtIl+GxkVoa1q8E0XlIBmueM0aDg80WsKEHI0/tgz0p63Kk1iG6XpmnJdLnrRzFukdBFcqBmql3dedKEHFU4rtT93miYMxDj5TUORDhYt/ZyBndTSrr3NQIZMfe4qVd5qlIfKixbu3QmrUbZ6Cqao45AzUM+o/ZzhhV8xm4GocHqopjQwSA5QZrOj1ZTwRU32tW+6cGjmIcSc6fbNzsGahk0uHOVApv2/bwTUqXyEDJ5p3RPKyBtNUA4PFV5dLUj1rS+1qRUZuFJxVJ2IkmZy2HlcsM09kXYUA4PWtQDzB7Ugt1A6VV0Z3ZjpaQr/AAc1V1DT0ypVa6EwqOg5qvcRZK4GcUmilM4bxWPItY4x1btWFHwoxWt42Ym/jQdBWSgyBXm4h3Z6mH+G5ZiOSKshcCqsQxVpTkVz3NmKBk0rLg4HehPvVIF3uPQcmmtzOT0OD+MGoiy8PfZ1bEk3avAiW716H8YdXF94hNvE2YoeK88PWvaoR5YniYiXNIEzg02nKQM5pnatjmF71Ko4qM8KPWpE5WkA4DJrf8LXx07VoJgeAcGsEdaskmPYR1zmsqi5lY6KEuWSZ9DvKJ40kQ8OAaWPsKxvBt4LzQIGY5YDGa3AmK8aa5ZWPp6UuaKZOig9KljZoyMdKqpIF4NXI2VlySMU0xtGhaXe7Ge1bVjDNeMBEpIPU1jaNZte3IVP9Xnlq9EtIorO1EUQHTk03MxloUktIrGPJw0h7+lUXuC7HnJqzqkhxnNYiTqJ/mNc05XZrCOhc1K8VLMxq2HNYiT4HXJ71Tv7wSakUzwKcSR93pXXSV0Ddjz3Uk2x6ZpcYydxyPxr1O0f7PDBDnChRXlPhtzqXjUzNxDD0z9K7TxFrcVtu2tkgdBX0cT4uSNTxDrNtZQyM8gzjgV4f4iu7zxFqJjtVYw57Vrzx3/iK/CJu8knmvQtN8OW2jaaDsG/HJxRuJOx5B/wj5srffMv7zHesCFTJfu38K16P4qceXK54HavP7cqqSsTyawqKxpHUyLtiZ244q5oEZF6JQPu9DVWdCWZscVpaIVSOQk81izoSKXia6e7vCzsWI9axRWhqRDTuaorVrYzkSW7FZBVhiGcn1qsn+tFTHhsUxorkYfinSPuIUUkv3uKRRg5NIdhUYZ21Nbn58VWj5k4qeI7ZRmk0NEjsyyH3qmzEsavTDnJqnKuDmhDewwtSMcUmDmlYVRA3vTkJDgjqDTaUHBzTEtD23wNf/2jocYY/PEMGujjYYwK8p+Gmqi11H7PI2Elr1U8OOwrycRC0j28LU5okrcjioWBzUoNMbrXMdYzBoZcgjrTyMCkFMZ1fwpOzVplzgHtXpjzmJzXmXwy41t8969JuIy02McV6OF1icdSKvqSDU1BGRVmK/jfGTiqU1lhc4qr5WCfWugzdKL2N5ZY2HBFKCpPFYSFl4BqxFOykVNyXSNkpuFAG1elU4tQAGGHNDagDx3ociPZMSdsscriq4Cn61MbhH64qEFHf5TVw1LSaIpAvTvUbqAtQXsxhk2t1NPAZ4g/atJxshwmr2IJcc1TkiLH2qzI4D4NN3KWAzXMzvgzOktAx5pv2Fcda1xCrjrSG3YfdrJxNVMyYrOQN8ik1a8qRcB1IFa+mEwSAuua2J1trtANoDVpGnc56mI5Wc5DtVRgUlzOAuF61bvNOkUkxHis57OcdRT9mxwqxkZ0u8uSDT4mfIGTV37M/Qjmhbdtw+Xms+Vm7nEdE2zDNV9LlZV2p1qo1o7jpRHZyRsCMiqSMZuDNC3iPmhs59qv4+XpVCMyLjirEZYsAQas45NImVATzTsBe9DcAYqFnyeOadyE7sztYl42qeabpFsQd0lE9uzTbz0qzDlcACobOy6UbEs8QYEAVk3MEiHIFaztu6DmmnOORmluTGRmwXLQ/eHNXU1BJVKv0qvdKCM4rMlyG4yDUu6NVGMtya9tldiYm61lzQSpk4JFXVaQENu4q/pzxyzqso4PWhJsqVoo5lmZTyCKb5jdK7zVNKsfJBUAGuYudPCMTHyKTpsiNVMzYLiSOQNz9K05tXDRAFcVAtu6nlc1etbNJSA6cU1Ezm0QQ6ju+6pq7DeEdVNaEdlDEmEQGnvbgrkJxStYy5kUX1MIpG3mqYuFnky4p11E+/Cpmo0tpuy4qWyrXLMEUMkoBOKnu9Mn2hrc5Haq0NpLnnitCPzoQPn49KcXcymmjFkhuEOHBzVm1tpXOADW/EImAMibjUwljj+5HiuhUzF1raGVDp8p61MunsDzV77SD0p/mAjk8U3FGTm2VUiMYxSnI71BeX8cGdzVmSaur/cqbWKjScjaXk0zy98gPpWRFqLO3HerSXD+W7g8qKUp2RoqGpwnjYL/AGwVHasqIfKKk1O5a81GWRzk5piEV5dWV2elShyxJoxU6Co0HHFSx9RWBTHrw3NVtb1BNL0e5u2IBVeKsvnIrzD4za4ILWPTYm5b7+DXRh4OcjmxE+WJ5Lql097fTzucl2JqiOTTic/jTV4PNe4lZHhSd3cQ9aKVuuaByaCQboKkh5pmKmhUhc+tIpEkS5cD1qa+XG1R1p9tGcqcU24w0xB61n1KW56T8KbvfaSQMclcYFejhM8HrXi/w3vBb64kRO1XNe24AxjuK8vFRtI+hwM+aBBNBuFQWdrcXF4kEbHBPNX26Ve0BQLl2P365kztlsdTpcEdjGkMWOOtbBlyvBrnIpj5hHfvV5bncMigwYmqSELmuWup8SEhua6HUG8yA461yd2SGORScTSDMq+kZLvzQc1tWNwssQNYl4u7NVYbl7fIBram7Cnqcj4fvW+0utr/AK2TjIrr4dD87a10xZjzWT8NNBaS2a8f73bNd/bWzKCZOvavo4Hxsyjo9rb2k4WNQDW1qcqvCI/bmshQYr7ceBVLW9R8tJXBwqjrWuxmlc84+Jd8qXf2aE/UCuGEhC4JrfvIn1S7ubuUnYp4rmJd0l1sTnmuSq9TqppWLUqf6PuqGxkYbgOlaNxF5dtsP3sVlWxIdgKx6mz0RVvD+8NVQeat3Y+c1UHWtEZMkXHmLUsnLZFV2B4qZOgoGhrdfeo5X4xipH+9xVd85poHsLCf3gqduJQarJ98Yq1LjcKGKLLcoyoNVLgcCrandAKry8rUosq0HpTiKQjiqIZGetGaG60lMLlmyuWtrqOVDgqc17roWorqWmQzoQTjBrwHvXdfDnWvs119kmb5H+7mufEU+aNzpwlXllY9XQ04iokYbuPwqTJrymj3Iu6FbtSAU0A5zTx1qGUdN8OzjXgB3r1cxfvAa8j8Avs8RRA969kk/wBYO5r0sLscOIuSBVKfNWVcqoc4q5I5wVqhOOciuuxjTvcgbg5pN4pGBxTSDiokktWdit1HF89KglfB604nt3qrMcN1rn9opOyLVmTCY9qFmZDkGqwJ6inZJrog7DlTTRBfu8soNX7S88uDYwqEqMZIphHtW0p3RyrDpSuFzKHyRVRnI5zVllGKiaPI4rnkdtOy0YxbmReQasR30i9sio0i5wanWFalGsmrFu2v9wwy4NaltPHwScGsVEA6Cp0cgYreLR5tem5PQuXt5z8nNVV1Dswpp5PNRsimm2iKdJotLeRkjIqZJYm6YrN8sVYiVcVw4nEKjHmN+RmgJYxSrcRFgDVMKpNMkVV5HWvOoZvGrLlE6LNYTQeop3mRHpisQMSeDUm4gda9dSurmboGtOVC7siqH2iLJyarPI7rtzVRrZmOQeabkaQomobmE96UXUI4yKx2t3Heo2hcDqc1lOoo6s19j5nSRT25/iGalEsBOMiuWVWHBY5p21+zmuf67FB9WbOlMdtI2Dj86a2n20np+dc0FmHIc5p6m5AyHOapY2DD6tJdToBo9sf4gDUttosIbKsN3aua8+7HRzmp7bUrqE5ZjWsMRGWxE6U7bnSS6Mz/AMeRUJ0AnnNRW2vsFAcc1ONfFbKSZycs0xg8PqOWNTx6OkY461Cddz0FNOtEjGKd0Jqoy99jVBimssSDDEVmy6q7jAFZl1PK4OSeaymxwpybL2oalZ2xOAC1c/eeIsMRFFStCrNluaT7NGTgqK5ZRnI7oRSWpWj16WQ8Iau2V3PPMgkUhDRFaxochRVuJQpGBitKUGnqFTla0Ot0+K3aBem6rZs7dgRgE1zUM7oBg1OLyQfxGvQi76Hl1KdtWGpQrBNhOlVULHinyzNIfm5pqNipnoELMr3mmx3SEOeTWFcaQ8EnynK10zSccdarygvyeoqLnTCXKZtvb+WBnrVi8PkaZM57CplTnnrVPxU/laBIe7VjV0RcJXZ5vH87O/qTUsa88UkUeFAFSquK8xu7O9bE8Y2r6mn5x0pmflwKRz0FTa5DdiPULuO0tJbiUgKgyTXzZ4u1d9Y1me4c5UnAr0n4ueIvs9qNKtX+d/8AWYrxtuvPWvYwlLlV2eNjK3M7Icx44pmeKcPummjpXYcAMaVOvFIwoWgCROZBmrspUlQn41SUc1ZtBumz6VDLRpQqVYcdBWdM581jWlK+22duhrHJySTSGzR0i4a1voZlOCrDmvoDS7r7TZwyDnco5r51jOFB9DXtPgG+F3oUYzl061x4uGlz08vqWdjq3kwpzU+jzkXSkHmsu6lwmBzRZTFJFNeaj2WzsDMRIxFT2kplbaOh6Vk2cqyuMnrVydHtcSYyo6GgzZbuy8GVPeueuwSxNbN3eCeFfWsqZdxNUCMuYZ68iqUsYLc1qyxdeM1TkjIPFBSZD4Zu3tbXyYOgroI7maRxuPWuX8MTR/2jLAxAIxxXS3NxDakl2Ar6aL0PjpLUq67I0ahgcGuK8TXzfZPJjPzPwa3Nc1aG4XCMMVyF9cxvMrHnFTOdkNRK19GLLQ9g+8RzXG6Ou/VFJGea6nVLj7UjL/DjpXP6WRb6mrN2NcspXNYKxd1qMx3G09SK55flujXS+IJBNch06YrmpOLoVJoxl4vzVSYYatG8++tUZuHrRGbEk4C5o528U2Q7iKlAwtMEQg8VC3LVNjAqA9aaBgvUVZPzEVVB5qyp+QEdqbEi1bncpWmv0xRZnOTUsi8E9qg0RSIptSSLimYqhMgbqaKVhyaSmQxKmtpmgmSRCQynOaiopvVAnZ3PcfCmrJqulxMG/eoMMK3gwPSvFfBmtNpmoIrHETHBr2KCQSokiHKuMjFeTiKXK7ntYWtzKzLIOacvWogemKcCc1ys7jb8Iy+X4itj717g65ZSB2rwTQnMetWpHXdX0AGXZEfVR/Ku7DPQ48QUZuG561Um6Vf1BQozWbM2cV2cxlAh4zUMsgGQDzSTsUFVSxPPevDzDGyi+VDnUtoPdj1qKUbhx1pcnvSgjPNcGDxMvaahTm7jFGBTgDmnY4zQM54619RCSaud6d0Ob7uKbipguRzSbcVqyGR7KUx8VIOtKWArlxFeNOOrOapUcXoQhOeelSBR2peo4pKijVVRXRrTm5Id2oB5pmcdacvzDI6VsaWFJpN1BqM0ajsSbs1JEw6VXB5p+a5cVR9tBxBIuKOc0yXoahSQg1KDuFeHhcqlTq8zKnsRZo3kVKU4qMrzX0qVlYxEVznmnbz2pu2kPA6UMpAzk96QYNRM3pSq5Fc9aHMjVCstNwaRnNMMoHU15E6Erm0WSgc1InFVftAxxQJ+alUJg5FiRsjGKrsR3p3mjGe9LDBJcyDap2969XD0GjlrVlFbjrSB7hvkHTvRJGY32N96uisrZYI8Adaz9XtWD+Yg4r0PY2VzzIY1SnYzADnk1Io7ioVfkCtK0gLjkcVzVaqp7nW5palUbs9DUchxwetbq26CM8VhTj941ZQq8+w6cubYiA5p2KF+9zUmwEcVvE0EWpkpqrinrViuWUIx1pWPFQqeKdur0MJS5tWeJmOI5FZDgeacDzTAacPWniqVtUZYCvz6MU0xx8tPxkcU2bhK4EeqMXqKyfHDhdLijH8VakfLgVz/AI5lG+CIHpWOI+E0pbnJgcgCpeOgpoxSjrXl9Tv6DmYKPesnxDq8Wj6RNdzsN+PlFXbiVUDSSNtRRkk14V8R/FD63qTQwsfs0ZwoHeuvDUXN3OLE1uRWOb1W9l1K/mu52JZz3qg3Wnu2Yxjr3qMHivXSsjxJNy1FXlTikQHNKnANCcvxTJFcHNOVOMnipGAC5NR8tSCwKvWrdmOM96rr6VbtgTIFXpSZoizffLZ/WsnBzyK0tVfHlxioTFgA0gZGgG0A13nwv1Hyrt7VzgN0rgkyZBitLQrp7PWIZE9elZ1o80WdGGlyzR7bdt84ApI3wMd6hjkM6pJjqBTwCDXjNWPok7o1bCdkdc9K6VL8yWxjbkEVyMDEYrUtJiuM0AW94LFeh7UP2psjBmDLSF8mncliMBg+tVnQE1OxqBzzTGjyGx1yWHWftCN1610N7rMt2gLNniuCuomgn24Ix0q9aXuECk17ikz5OSsaU124bGapu7lgajBLzA9qutHuKgDmom2JMhCfuyfWsSRCt6PQmurkt9kY+nNc1ersu1PvSgrlpmle25ESEDORXLXh23gr1ddJ+16JHLFydteXa5CYdSKN1Bq3ErmuQXbZKkVUX55cGrcmCyg1CVCyMRQhMgmwJcCnc4qJzmQk1NnjNBKIicAg1AetWQMnmoZRzxVIbIwKsw8xkVXFWLb0pslEkZKMBV0jctUJjhxV2E5jFQzWJVkBwaiq3IMk1WYYNAMhlHNR1NJ0qE9atMzYUDrRRjFMQ5SQQRxXpvw+8Qeagsbl/mH3Ce9eY1Ys7iS2nSWNirKc5rKrBTVjelUcGfQannBP0p2QDWD4R1mLWdPALAXEY5HrW0pOea8ipBxdj26VRSiW9OfZqluf9oV77DIWggbttH8q+fbc4voGH94V77ZNu063I5+WtaDJqq468l3riqLjpT3fMhBpsldiZKhYrXiEpkCqHatWUblxWXKNr14OZ0tbnPVWolFJ71IkZYjjivPoU25aCghVPy4pAeakZNvNPij3EZr6nDJqKuehDYYWxQHBOKsPbZHFRG3IrWo5dBMY5+U461FHlpB6VOYtvNAUKQRXlYjCTru7ZjKlcdgYpmOeafTWrtoUvZRsaxjyoY/Ipd2xaDUdxxEa66a5mOTshDcIx60oYHoazcnFCysprueGTRz+2szS704g1SiuCWANaK/Og4rkq0eQ2hVuRZOcd6mjYjrUZTDZ70+sUaPUlLHFA5FIvC5PSs+5vvKlwORW1Ki6jOHE4uFDc0gpqNxzTbW5EyVI3Wpq03B2NMNiFWV0V3FNCk1KVyeKsxIi431idLlYotHxULRZNa5MDDGar3ccYTMRzUciGpsoBAD0ocLjjrSbsNz0pCy56U+WISbZs6dp8ckYkfHPatNIkhACAVzun3zwuFJ+T0ro4pBIoYd676KjY8DHKpFjtxpThxhuhoJ7UyU7UzWtWShG55cHLm0MuaxCTkjp2q7CmxQBTclzk1KCcV8hjMTzzsj1o1G1Ziyttt3Jrnnyzk1p6jMVUIOM02K2DqDjmuvC/CejQ0Rl1LG2ODU93alF3gVRDY+td6Z0aMt5HrTh0qsj84qaNs100YqctTlxU3ThdEucCjdUecnNKOte5TgoI+PxFWVWeo9Sc1Kp4xUIIFPU5NcWLqp6Hp5dQknzE69KbcA7Kchz0pZRu4HWvOue49itb/60VyPi+XzNVZQcha7KNCjEkdBXneuTmXVJ2HIzXJiJaGtBalXr0ppY9B1pjPgcVgeMfEEeg6W7lh9ocYRa46UOdm9SpyK5z/xQ8TLZ2Z0+1cGZ+HweleLuSWLE5Jq7qN3Jf3MlxM5Z3OeaqRLuJNe1Sp+zjY8OtVdRi4CpnuaixUsvBpg61qYCqDT4V5yaT+HNSRjgYoELPjIqJecY6U+cZIHrTtgjQZ6mkMRVO4Vo2KZJbGMVUgQ43HpWjar5ULnHWkWile5e5WllyQVTk08x7pAfWrVhFtvo2f7tAFG1hcHlcHtW3oOlST6rDuHAOTVm4tHuLgyxJiNa6fwbYsUa6lHHY1jWlZHThoXkdPboFUIOgFTlMCmxjCkjvUy4K15Mtz6GKsgi7CrquAOOtUwADxUqmoGXkl4608PVPJxT1LdfXtQJosbuaOtMT36048dadxHlurWsMsh2jkVzN1C0E3Tiu0uIVRifWsa+iV+CK9w+UlK5TsZFfaO9blvCC6E9K5jyngl3L2rp9Jk+0oo3cip3IL19GBHx6VxuqxkSEgdDXoN7Btsd3UgVw+pYctgZFWo2KR3fgvU4zpHkysM4rz3xxa41R50Hyk1s+Ekcy4OQDV7x5ppj0sygZqm7hDc8yJyBnrTcHkmgEg/SpJiNo296k0kZ5+/zUjHsKYww9GeaozHhu1JJx1603PIp8gyM0DIRx1qS3P70VGaIjiQGmSWLj/W471bszuTB7VRnOZAas2jBe9SzWJYk+9gVWlXJ4q3JyARUEgww9KkplVhxzUDDmrUg9KrP1q0RIaOtOPSmjg041RA3pSg880GkFIRq6Jq02l3yTwseDyPWvZNI1WHVbNJ4yN2OR6V4Pmt/wtrsuk3SnJMTHkVz16POro7cNX5XZntMb/6REwP8Qr3/AEw50i2IP8NfOVvdxXEVvcQsCjEHjtX0NoDiTQLRh/dripLldmenKV0mNuMrKKXlsUzUZFQgscCpLYrJEChzXUjW3ugBzz0rOv0IbIFahBqGaMPjNcmKo+1RzThco20RYjcKt7Nq8ClxtIwOKXdU0MNGBpTp2IXXPFJGSjCpWb1FQk85rtjodKjoWvO+XFML5NQ7qAcGqbFyj5ORUWDTy2aB15pAxuDTW6VNxTGXNIm5FTLj/VGpinHFR3KkRGtqO5NTYye1Mp56U2vYWxwy3HwDMqituMYQetY9mpa4WtsLwPWuDFM2okTDmhetOYHNIAQa4VozpexSu7oqCq8VlOxlcVu3FusyEYwfWs+KxImBr1qFeEInzGOwdarU8i9Yx7Is1YJpq4VNvekJrzq9XnldHuYHD+yhYA4U1HLLv68GmseaiY1hc7uUZJIwBwai85j1NSMMg1XZeakdhS5z7Uu7NNCk9qMEHmmAEnjB7101jOEtUGc1zVSpO6gAGtqVTkOLFUHVOpS4Vu4p8rBgAK5e3lYyjLfhW/bSb0rkx+KfJZHmSwfs9SdRxQxwCT2pDwMiq1/MI4zg8185Tg5zKpQu7GXdzGS4yDwOlaFneBFw1Y5JJz3qSN692lT5UeqoWRf1C88wbV6VlMeafM4J4qHrXQWkODkGplkIxiq205pyA1rTnyu5lWgpxszQU5AxSngVBE+Bg9alDE16TxfuWPDWW3qX6ChiTip0NQKOanQVwSk5anqxpqmrImjzWjbQhhkiqEYOa1LPmM4rnrzcI3E7lHUAscErL2BryC7nzLK7Hkk1614lkFvo9w/Q4rxHULyGyt5Lq5cKi5PPeuOLdU2hJQV2Jq2qQaRZPdXLgED5V9a8G8T67ca5qLzzsduflX0q54z8STa3fOQxWAHCrmuYr08PQVNXPPxNdzdh24+tOjbbUdKvUV1HHckl603tTpTkigDOBSGSopaEYqUgLGMUn3IwvekckpmkANyNxqMEs2O1IznAFS2qF2pDLcMZO1R1NaM0W1VQCo9Pi8y5XHarIVptQCAbQDzQikPmsMWYZeZO1XPDuk+cd1zwewrQkuLazQhsNJjiorG9IYyAYJ6USBGtqcsVjpvkqoDscCuh0WLyNHiXGCRk157rWpfbNRt4+wPIr0uxH+hRKOmBXDiGepgY63JY/uVJHwKRR8tKoNcLPWJF9akQZNNUcVKi1DGO24qVBSY4FPA4460iGyRRntTlUN1pikip44iwyaZNzzCVi2c1l3QOc9q63U/DV0rbrcb19KxbjRr5Ad0BxXucyZ8mc9JwCSKqC8ktpQ8RIxWvd2ssYO+Nh+FYN2pUnIxQbRR1lnrhvLby5TziorKCC4uispAFcS148JOw1NDqcgAJYg1dxPQ7gTR2V0EgIIBrW8Q3a33h90OCcV57DeklW3ZNdAl4s2nFc84pDSOCu12OQOOaYmWAq5qMeJCfeqacGgJEE4w9MAOamugMA1Ch5ziqRA1gc1IhBXBrrfD3hg61o09zEf3kYyBXK3ERgkeJ+GU4oAgK5NGMGnuuwA+tRE5poTHtkrzU9qflI71BnCHNLbNtkFBSZehm3HaadOMCqpOyXNXH+aME1DNUyqeV+lQuu7pU2CDUbHFCIkVyMGloblqQdaszFpKWk70AFAODRijvTGdb4Q8QtZTJb3LZtywx7V9keDJkuvC1nJE2VK8V8Hw5EiEeor7b+EEhm8A2ZJyQtctWCvdHoYeo2rM1tbTdHnsKr6FI3mYByvpWpqEIntyveqelWn2diTUrY9aMlyWZovy3NRkU9s5pCCBSaRnchcYFMp8lJGhZh6UrF8ySuRuCegphjfGdprViQBfu0857KKqxzvFWdjFIIPIorVMCyff4NUri3MbcdKbNaeIUiuOtOptApXNWPoIOKRetSIu48c0EvQYAT0ps8ZZcYrRihAHI5pbiMbDgVautTF1E3Y517MknFRNaSDkDNbG3BpD7Cto4lopU1IpafCUbLDmtD+IelIBjtUkcbSHCCs5zcx2UCNutNINacOmO+NxxUv8AY2eN9Ty3IdeKMcKab0OBWnPpckSkr8wFZrKyNhhik00ONSMiNvvU1uhpzdabUM2TsQNmoXbtVtYHmfbGCSa0IPD08w+Y4BoUGyZVox3MIMMYzTkCnqa6EeFzjDSc/SopvDEygmNs0/ZszeJgzG2L2NQyLg5qS9sbq0JLqdo71VRyw5qNTaMoy2HUuDTdwBpytmgYZ5461qaddBRtbgmsluuRT1kxzWFWCmrGVSnzo6VrhETJasG9vDK5A6VBJcFlwTUPUcVhSwyg7mdOgo6kyMSanJ2rx1NVowQKmGXI2811pGzG9aVRzT1jZmCxglj6VtWHhu6uFDS/IDWihcynVjHcxePWnoAa6b/hEm2/63n6VmX2kT2WSwyg70+Roy9vGRQCY5qROaFGRntUkS0FX6jlWpkHStLRNO887pRhaNUsxBLuj+6aqxi6l3YqKKlSV4jx0pig0so4ANKpT542GjA+JGrQ6f4ZkmuW2oRXyJ4z8UTaxdNHCxW1B4Ud699/aZvRB4Zt7dTjzM8V8sdqWGoqCuctepbRBxjmmHrTj0puK7DibuA609BlwKZVi2HzButAhsww9AOCKWc7pCaRetAx5Ys1LM2MAU6NRnNQy5L0gFC7hWhbR+VDuI61DZ2/muB6Vsx23mzrCOFXqaTKQmnOsERmf7x6Vq2Me2zku5R8zdKpLCtxcrEn3FPWtrUUEdgIYxlcUIo5ia58y4AJzk1uaq8dpZQhcb2Fctdr5dyMDoanvJpJtpkJ4HSkwREkxN8rn+8K9q0eQS6dCwOcivDtw3D1r1X4f3/2nTTCxy6VyYiOh6WBnZ2OrA+WnAUD070oFedI9gkQVMh5qNBTgOagllpVBXmnhRjpUUZyRVhBnigzYgUZq3EVC81X2VKgwKYrmfHqBQfSo3vjKMAD8qo3qNayYb7vrS2siMM5r1InzdicG2kytxEp965LxR4ftXjaS3wp61vXzgNhT+NZV9K/lkEZXFbJlHk+p2/kSlfSs7pmun1u2eaR2Rciuc2hZNrjArVEMbBMyPgnityyuiBtB4NUxo8k8XnQcj0pbKF2fYQQw7UMaYt8NzHFZh+/itW5jdMhgQax5T8xFIb1JbpR5G7PJqmuO9SSMduCaiAJGRVLYzZ7V8CZrS6juLKZgsjjAzWH498G/wBi69JNcIWtpTlW7VxXhXU5dJ1NJ4XKkHt3r1TXPiLp2s+GJLHUIwbkD5W70mCPHtUtHs5ijn5T92qGKv3941wNrHcAeDVE8CmhtBn5cUsX3xTaFOCKoktTckVZhBaLA5qvwyZPWpLGTazKehqDRMGFMkTI96lk4Yj8qaORzSKKuMGmsMGpZBg81EapGbEopKWmSFHeigUDJY/vL9RX2b8D5PM8AwjPQV8YKcY+tfX/AOz5OJfA4XOSB/Wsqh14Xc9F3fLimjg5pP6UbhnGa5JVYx3PTTFzzSvyOKMcUAZNVGalsO9iLYzHpU8SBeO5qaNNycDr3oi8tGZnkQFQTgsKu1jGdXSxyfj7xjb+FrUZIadvurXlEvxc1l5N8ETeXnpVL4i3D+IPiGtmrboQ2Bg8V6db+C9GgsIoGt1Y7Rlq4MTi1ReoQpcyuZvgv4pw6tcpa6inlStwCTXp74kjBBBVhkV8+fEjwjFofl6hph2xg5wO1ep/CvXH1nwxC0xzIgwSa6cPXVaN0KcOTVHQTx7W4qLBrUYA8betJ5S9xxW9jSOIsZmanhcKQasNZg8rVeSB4jkilqjVVFMuLcKQMGmyyAqeapBh34p4HvT5hKkr3Bqbin9eB1q5a2RYhm4FCVyp1FBEVvatIRxxWvBAkEYYikjVYx8nWue8YeLNP8OWbzX0ymQD5Y89a10S1POqVXN2R0kt7DAmZZFRfc1Ri8QaZNLsS8jLema+Zde8Za34x1IxWPmLAxwqLVa68KeJNOhW6kEwUc8NXLPGRi7DjhnLU+t0dXQGN1YHpg5qpd2iXKEhQGr5y8AfEfUNIv0tdTkZrfOPm7V9G6fdx39pFcwMGjkGQRXRTqKojNxlSZz1xGYmKsMYotYjcSqqDINbeqWfnR7kHzCpdIsvIjDMMuf0o5LM6vrCUbliyso7dFCjLmtAhYUBmdUHucVR1e+h0jS5r24ICxjPNfPOqeKdf8bavLDprOIAcBVNTVrqktTljF1Xc+h21fTA5U3ke8e9W4ZYZ1BhmRwfQ5r5ub4f+JfL3lpCep+aqNhrniHwbqMf2kyCMHlWOQRXPTzCMnYuWGsfTlzbRXcbRyKMmuE1zSmsbg/3D0rpvCHiG28TaNHd25Akx8w9Ku6xZLfwBcYYV2tKaujOlVlTlZnngiAXmmkY6V0T+HJiMK34VWm0C7jBIGa53BnprEwfUxiDjpTDVuaGeA4kQgfSmDaw5qLNGqmpbFZlJHFA4GO9SvgHjpUZXJBPSpKLUK7lz2q5Y2klzII4FJz3o0qwmv5hHGCEP8Vd9pmnw2MKogBfvWsINnFiK6hoirpOjQ2SK7gNMfWtZs4ySEA9eKg1K/tdLs3vL6VUjQZ5r5/8Y/EfVvEeoPY6AHSEnAK960nVjSWp56U6zPoISRuSqzox9AwpJFWZGSQDBr5Wub7xb4bnjubh5lAOeec17n8M/GKeK9JHnEC7iGHFRTxMajsVOhKnqiTV7I2lwQv3G6VUjHIzXWa1biezYkfMveuVHBwexq5KxvRneOp1mmYFqoHSodcH7lf73anaZKotRggkdqoX9z58xA6ChGNnzFNc0fekUGnYpI/mnX0FU9jdPQ+f/wBqm7/0nTrYHpnivnpjXr/7Sd+Lrxn5QbIj/TivH2q6exwVndiUUUAZrQxFVSTVu3T5CQKroDjNaMBVIuTyaQFDbuJFOAwcAU9yAC3rTEOKBolQcVCyl5MAdakXLHjrViCLY24jJNSUjQ0y2YsBjgDJq9aBxZ3V1t2jgCpYY/J0pigPmSkD6Vo6rbiDS7OyhHzPy59aVzRIqeHrJp24781q6wiQWpMpwVFR2sg0eIJG26V8AD0qTxxYy2+gwTuTulGTTFc4K4mDXG5TnmrN/IAiYHUVmdME9R0qe5k3BPamyU9QRcnmui8Iak2nanHubEbHDVi20eUyasBAo3A4I5rnmrqx0UZcrue4oyuqsvIYZqVVOa5jwRqyahpqxFwZk4wa6eNstivLqxaZ7tKfNG5KKkTHTvTBTlODWLNGTAVNG2OKrg+lSIemTQSyypyakU8VUknVRhOtTQB5FznFNEMsa/pokDYWuEvvM0+bHO2vXr6Ddk4rjPFekCa3ZgMGvRhM+escp54nQkHmqks6lSjDrVON2tpTG2cA4qS6XchZetdCYFWwt4zcyJIoKt0rmPFmjGCUyRL8ntXYadEcFyORVq8tkvYGVx2qlImSPKdO1KWxlwDlO4rUjuo5b2OdMDJ5FQa9pD20rsoytY8MpRv5Vonck7jWbWKaJJIgM45xXEXkWy5YCtnTtUbesUhyp9ah1iIC5BA4NBRgTcGkiGTUl3gSEAUlvy1UjPqNAxIOcVamiV4wV61XnGDmp7R8oc80DKjpjpTXHarUqHccCoZBxmqQMgoHWg0lBJZRyRjFNjO2QnvSR84pxXD8VJSZdB81DUKc8elMhkKtg8Cng/McVJdyOUfNioTw2KuXC5UMOtVGXd061SExjDHNKopRzxSdDTJYjdaUGkNJ0oEO719Vfs1XO/wxPHnpivlUHivo/wDZjuv9Eu4c+nFZVtjrwvxHunrUbHBzQrZNI9eNi6UpbHqQRIrcU5TzxUIIxToid4rowkXGOo57GZ458RL4d8OzXYOJMfKK+b5vFXiPV7l5oZZdrE4CivVf2gpz/ZFvCpwrdRT/AIX6XbQeGYJfKVncckipxmJ9irmNOnzM808EWV7ceKLea6jctnJZhX0HKN4QDsBmqohtw+YoUVvUCrQOSK+ZxWJddnXCHKcZ8Wo8+FnwOg4rhvhp4+tvC+myW9zH5hP3ea9H+I1tJe+GZIYV3SHgD8a4Dw38LpbuITag+wHnbivTwGKjThqyKsOY2ZfjOvmlorTj61raR8YdPmcJdw+XnvmmW3wv0hVw5BPeqmpfCqzkU/Y5sHtxXYsyhfcw+rnp2ieI9L1mMGzuVY+nStdl3AhgCPWvl/U/D+u+E7oTQPIEQ53CvTPht8R11Dy7DWG2y9Fc9676OJjUMZQlA9GubYj51FQAEjb3NamdwBU5Tt70JGg+Yjk1vyX2KVdpakdpaqgDSVd42ZJAQdzVO9vYLC2ae7lWOJRnJNeH/Ej4tSXJk0/QchPumUd6rmjDcycpVGdr8RPiVY6BDJa2Dia8IxweleGQw6x451sSTGSTe3U9AKueDvBGqeJrxbq9LrAxyWbvXvfh7QLLQbWOG0jXIHLYrxMdmMaasmdFKgupl+C/B9p4ftEwim5I5YiusMYmQxyqrKexFKvU4pWYIu9yFQdz2r5h4mpVqaHbZJHinxg8KR2A/tG0UIpOSB2ruPgJrUmoeH2tZGLGLpmuK+Mvi63vIv7LsiJB0Yiu3/Z+0OWz8OteToUeboDX1+Wc3L7xwYmx6mnOM9KgudVsLZ8S3MaEdtwrzX4zeOG8PQCx05sXL8EjtXjFlo/ifxOzXCGZ1bnduxXfWxMae5zQpOWp7D8c/FEEnhoW1hcK7S/e2n3qL4CadHHojXZUF37kV5kfh14ldVEkbuvoWzXuXwx0ifQ/D8dvdjbJ3HpXh4/FRnHRnXTp8p1rSOCAO9cD8abOCXwyZmjXzV6Gu94L+1cH8an2+GcfwmvJws37Q1sZn7OEzva3kTH5BjAr2R3UMPmUD618keGvGF94ct3h0gNvk6sBmrz+K/Gd+26MzbT/ALNfV08XGEbM450HJn1YArLkOufrShMDJ5r5TTxJ4ytDmR5v++a6PQvi9q+nzLHqcbSJ3zxW8cbTkYyw8lsfQstpBcKVlQHNcrrXh9rctLAMpV3wh4v0zxPbK1nKqzDqhNdMf3i7HXNb+7NXRMKs6b1PKZkCEhuvpV7R9Hn1CUFwUi9a6l/Dkc1+ZT9wc4rahiSFNkCgAVCo2Z0VMZpZDLK1isLcRwgbu5qDWdZtdDsZLq/lVNoyAT1rC8Y+MbDwval55Ve4wdsYNeB6jqeu/EXXRHGJBbluAOgFRWrxoxOeFKVV3kX/ABj4r1Tx9rQsdPDrabsKq969S8A+DLXw7ZxySoJLthlmI6VJ4G8GWnhq0U7Q90R8zEV1gyW68V8vjMc5uyO9RUVZFDxFpVvrOlT21xGp3KccdK8Z+FTSeH/iJJpxY7GYgivbdQvIbCzknncIiqeTXi/gDdrvxTkvoFJhRj834V0ZdKUpJkyfuu59AagP9Fk9xXGkAsa67VpAli/0xXIgnFfRSOegSLI6fdY4pydcnvUQ61KhGam5s0TgcU2H/WOeyqSfypwPFQSP5dndSE4wh5/CqvdEM+NvjHeG88d35zlVbAriCa3PG9x9q8T38uc5c1hGto7HnVNxOpoHWinxHB5qiCe3G9snpTjkA4Oc1IuI4SQOtMVS/A6UmABAyhz0FRk7mJ6VPJxHsWoF4OKBj4c5JrW0Wzk1G4WOMEgHrWaqkLxXX6RcxaZo5W3G+9n44/hpM0SNb7OrmCzgAZgfmPpU/iGa3tLpYxhpEGD+VO0NFsbZ7ic5kAy2a5y0dtV1eSSQ/KWqVqWaWkadLc3kdzLkqDkZrqfHCxahokcaYLRjGKqtc29vatCrgBR1qhFO94WVCdh6VrbQhnAavZfZ4VYdT2rJB3detdP4s3AAY+T1rmE56dKhgkakBxCop90wSAk9afbw7kXHNQalkKFrJasvoP8ADmqT6bqCzRk9eR617Xo+oQ6lZrNCw345HpXgtqP3gzXXeG9Sm064VwT5fcVjiKXNqdeGruLsz16M5HvTlIDVTsbuK8t0mhPUcira8815cotM9eM1JXQ8uQeKTLN0NSQqGOamwoGTipsNjYY+5HNTy3sNsAHYAms271FYsrF8z9sVDBYyXOZLk8noKpEs9VcLIvy8msvUoBJGwI61pA+WSD0qCcBhXVFnz5474s00287OFx3rBS4/dbT1r07xbZq8JY9a8xu7cxSMVHeuqLugZe09wQVqwCUY1nWj7cNmtHepKkmmSzLu7ZbyRkZeD0rz/wASaTJpt1kKfLJ4NerGEbtyjOaoeINPW+tGXbk44q4ysS0eSZOVdeMVakuzKq7uopl1bm2uXicYweKgI54rVak3K1wcyE0tueTST/eIpInCjBqyWyaUblNRwna1OLbl4qFetMSLec1DKOtSQkEVHLndilcortTae4NMqkSPjPzCpST5lQDrUyHOPWkwHEcg0+N8cGkNRscGkWmXV+aM1TkGxqkjkwQD0pJhk0kUQ4wcikbk8Up64FGKokbSHrT3X0plAmFe8fs0XG29uo89cV4PivZ/2b5CPEEyeo/pWdb4Towr98+koZPnINTOaowt++b61ZZs4rjumj2lEeDT4/vjFQA804PhhTg7MJx0PO/j5ZyTaFFcIpIj6/nUHwp1e3uPDscDSqJE4Kk16J4l0yPW9Fls5APmHFfNXiDQNZ8KXchUskGeHBrlxuH9tGxzQnys+h45ImfEbqx9jVgDJrxv4SS6jf6sZJpHaFepNe1MOQFFfLYih7GXLc7Yy5kMCIyYlANO3YGFGBQoycVBqF7a6dD5t5KsaD1NZwjKWkR7Eqg8+lOAI71x918S9DhkKLIGx3rY0TxRpWtYFnOPM/u1UsNVirhzpmvdW1vfW7Q3UYZWGDmvD/iN4Wm8O3ovbDItydwI7V7pjpnvWd4j06PWNJntZVBJXiujB4mVOaTJqRTRlfCXxaNc0gW1w+bqIY5rqvEev2mg6e91eSBSBwuetfOPhLUpfCXjFlkJCBjupPiH4kuvFWurbWpYwE4VR3r6yFdclzzvZ3kL4z8a6r4w1L7PaFxbE4VF711vgD4XjdHeayP9oRmt/wCHHgaDRLSO7vlD3bDOCOleixv8mBwteBjsyd3GB106KQ20t4raFYbaNY0UYAFS7SeopFI3CodUv4NLtGuLuRURRnk14SjOtI6LqJJcPFawmeeQIijJJrxb4j/El7p30/SGIT7pde9Y/j/x5eeILo2OlB/IJ2jb/FXXfCv4UmTy9U8QKf7yxtX0OX5Xy+9JHJVr2Mf4W/Da51+6TU9ZDLbZ3AN/FX0dZQwWVqILVAkcS8AfSkgijt4Vt7dQkSjAAFS4yrrj7wIr6OFLkWh506nMz5W+IMra18QnSQ5XzAMV9BeHrODTtHtYYEVRtHavn34i2VxoXjuW4mUhS4IOOte1eDvFmm6npUGZlWVVwQa+ezNTb0O+lblOrV+cAAj6VIBzx0rIfxFpSSiL7Sgc1rwkOgZeVPQ14MlNfEbDx15rlfHmgz+JLWO0Vtkf8Rrqs0ZyKdOfK7oRx3hr4f6Po8S+ZAs0w6sa62CytIVwkEYH+6KkBJ4AyPWnCtpV5yExrWtpLw9vGf8AgIrnPEfgLRtahbMKxSkcMK6cDHUU7J4zRTrziyD5s1rRNX+HuuJc2zuYd2Qw6EV9D/DvxND4o0WOZWH2hR849Kr+KdGt9e0aa3mUF9vynHSvHfhnqVx4U8bnTrhisTtjBr6PAYtvRnPWp8yPpMKCGYnAFeW/E34m22gxyWWmkS3eMEg9KPjL8Ql0Gy+w6a4+1zLyyn7teY/D3wNeeKL0ajq5YW5O4lv4q7cTi1TWhhRodWUPDfh7WfHmsfbL5pFt2bLO3TH0r33w34csfD9isFlEoYDlscmtPTdOt9Ls0trONUjUY4FWtvoa+ZxOMlUdjsWisiHaxNV7u6hs4GmuHCRqMkmptQuYLC1ee6cJGgySTXgPjrxbe+KtVGm6KHMRbaAveufD4aVaQ27ai+O/F934q1QaXpIYwlto2969g+GHhCPwtoytKAb6cAsSORVD4VfDqHw9bJqGoASXzjIBH3a7+9uEgjaSQjOOBX12DwaoxucdWrze6jG8RThQsKnnvWEDT7uY3FwZCaireTuzanHlRIvJ4qWJdzgVFHU8HEimueu2ouxa1LNxFtUc81i+Kbj7H4Wv5s4Gw81tXbBtoB5rifjNd/Yvh7eEHBcAVlgpSluZ1XZHxlqMxmvp5D/E5P61XNK5yzn1NNr1kjzZO7AcGpQNxG2owOasxIcdKTBEjneFQVYYCGLPrUUa8561HcSl3AB+UUirC52oSe9OhTcMkVCTuYAcipl4wF5J7UriSJ0RnkVE5zXQ/abbSLYHh7kjj2rJiQWNuZpT+8P3RWUJXuLoM5yc0blXsdPc6m/9jsHP7yWo9JLQQZXh2rJvyXZF/hHauo8H6dJqMgCDKoKEhp3Fulk8gMSS1dLoVv8AZPCtxeTL+8I+U1qr4dVfD9xcsdzjHbpzVHXJlh8O2sUXywk5f3warmHYy/GVhb2/w5sruRALuYtg9+teY2yFiK6zx14jGsi3tIPltbcYC1iaTB59xEqLxuAzSlsJbmxp1lOIDJ5ZKY64rC1B987e1fSlx4ftdJ+G5ubmNQ5TIJr5rvHV7qUjpuNZR3LkQWwJlFb9mucA1j2kZZwVFbmnqWlUAVUgidNo9++mbCT8jdq7azu47uMOh49K87vkJliiHWuk0XfbwZ5wvWuGtBHdQrcu51AJX7ppkvmzcAkVFaXcd2mAcMP4auw5PGOa5HGx6CnzajbS0ii+d+WPrWgrDbhOlVQmDkmiSdlOIhgUhNnpUy7uahC5HNOs5Rc2SyDnNOXr71cZHi21OW8XJi0Ygc15hKvmbsjmvYPFFv5lk2B2ryi4hKXTIRjPUV1QkDRkRusUu2TgVdkClAyNkUT2YkBVhgdjWZGjxM0bE7R0ra5m0b9swaHHegSKSVNVdJmQybScCrV9GqHeh4p3EcF4304RT+ei4BrkByTXoniNlvIvLAya8+voWtbko1bxZDRRuP8AWGoqmcHfk1EwGa0IY5GoPBpmRmnn5hxTBDkbY1SONwzVc5qaFsghvwqWMhbrTDU0q7W56VERkU0JiUqnBFJQOtMRPu4460wnJ96I2+YelEn3s0hjh2qRjuAAqIHIpwOBUstDcY60mc9KU00cdaYmPB45prCipQoIoAhxXrH7O8vl+LQv94f0ryojmvSfgMxXxrAB3qKnwm+HVpo+pSoErEdacxp8yhZPwqN+lcR70diRSMU5BmQVFHyKnth85zRHcmpsXGASIs3AAzmvnv4qeIZde15NK0/5oUbBIHWvXPiZrP8AY3haV1bbI4wteYfCXw417cyavfLnnK5rLGV1Thc46cOaR3vgHQk0PRYkI/euMtxXSE56HmmZwOOlICc18hVqe0ldnoJWRn+JNZj0LS5buQ8gfKPWvAdW1bV/GOrFEMjBjhVXoK9S+M7t/wAIwO2f8ap/ATS4JrGa6kQGT3HSvfyvDxlHmZy15tGLpHwku7q3ElxMUYjoRXJatZ3/AIH8Rxxs7blYbT619VRQhQP7g6V87/Hy8iuvEkEUJDPGcEivWq0I8upzU6jbPYvDuojVNHt7kHll5rRBw4HrXOfDmJovCVkrjkg10JOHHFfGVkoVXY9JO6PAvi5YCz8UNInG+j4RWEV54mSSfDBOcGtP44bDrMOPvd6534c6vHpPiCJ5W2o5wa92LlKhoctvePo7Jdunyjing4OOtRJIssaSwsGRhnipFx1NfNVbqT5jrWxk+J/Edt4fsTcT8vjha8L8QeItW8bastrAWWN2wqA4r3vxDodpr+ntbXIGSOG9K8J8SeFtU8I6h9rtAzRIcq4Fezlnslvuc9W5698Nfhfa6Ikd5qgE1yRkAjpXqO4EbVwEXgYFeRfDf4qW1/FFYay3lzdAx716wkiSRq8Lh0bkEV9XRcbaHl1L31JgcDpSqTmmoQRS9RW5hY5T4ieDrfxVprZUC6UfI2K+cNf0PVPCty0U7mPnghq+mvHPim18LaTJcTyjziPkT1r5wjfV/iF4m3srGJm544ArzcXyJXZ2UXJlv4baRqGv69DLI0hgQ5ZieDX0tbp5UKRr0UYrD8JaDB4e0yO2gUb8fMcVvIcZzXyuLrKctDtSaHgZOBTJ5Y7aMyXDBIx1JNPX19BmvB/i14wvrnVn0iyJRAdpwetZ4ah7WQSdjrvF3xWsNKke304CeVeMivPLz4reIJJd8COsf0rpvh/8HpL6OO/1yQ7G+YIRXq0XgXw+sAgjslZcYr6Kll0bao5ZYhJnmPgL4qSahdpZ6qu0ucBia9iRg6hl5UjNfM/xP0GHwt4xSPTztjLghR2r6F8KyPceHrOWTJYrya8rH4dUnoaxlzK5qpww9K8O+Mtr/ZviSG/hG1m5yK9yUcivHP2gEH+it9aywUnzFM4PwvYz+M/F8P2x2eMEbs+1fTljaQ6fZxW1soVEGABXzz8DrlLfxNtcgF+ma+iiDuz1BrbHzkhWXQerEnFUdb1i00Wze5vJAqqMgetXFODkVxnxP8PS6/ox+zE+cgJCg9a86ilKXvDtc8s8V+KNV8c6uunaUri3ZsBV716/8Nvh1beGbZLm7AlvnGSSOleM/DnxIvgvxGYdWtgFLbdzD7tfS+m6nb6nZpcWsqyRyDIIPSvr8BRpxjoceInJaInvbpLeFmPX0rkb++ku5CWPy+npXTajai6gO1uRXIXCGF9jDHvXoVG1sZ0EnqxlL14FLEu9h6VaUKBtI5pU6TnqPEYlU9CBOlWI+oNRbcMR2qZBWdWnbRlUqvOrkpXeRXlv7TV59n8FRWynHm/416rFy4FeD/tW3v7nT7YHjnipowUXoKrK6PmvnFABzS9MUqj5q6zisSKM44qdSVFRx8HJqXhRUFJEqH92fWqyryc9alD5GKjG53AUZNAyZISzKIxlj0rS+zxadD5s2GlPRfSkgMenweY5DSnoPSsq8uZJzuk70krgNuLiS7kJkPHYU22QiQVCjYNXLMbgzHtVPQhsnkfL5PUdq7jwFrMen2dwJCA7fdNefxsXnHoanmlZH2xkgUraDiz3TStdt20S6WdgQwrzy7v5dbu002FwqEkJXOnVm+wiMOc9KyDczW92ksTkOpyDSUbGjkjY8ReFtS0KYLdLlZPusD1rb0HTDp8dhNKMmVxj25qIaxea9FDFcy7tg4yKu6bdPJrmn28/KRNUSn0NIw6nqPx78Q/ZvD2n6RbnaXjG8D6Cvnhhhz3rv/i9q6an4oKRnMcSqBz7VwpTLcdKIEyRYsSMHtW5onzXqVh2UZLYFdNoFsftO4iiTLgjf0uwN9rhXHyrXp3hbwf9tkbnIHtWD4G0SXEt06n5uma9z+H2kNb2nnydW7GuWT5mW9Dx3xj4ZTSLpDakrOT90VUEc1oiG4Vhu74r0zxI1rqXjQWuAzKcCupbw7p81qbK7iUkjg+lYygbU6zR4c2cZzxTCwrX8Y6M/hzVRblv9GkPyE1lgLgZrCSaO2FRSR3PhaUm1eFuq1ojKvmuc0Sc22qiMnh66qVRjPelE8tmdrA327fSvKNZHl3px1Jr1nUx+4INeVeJQFusj1reMikieOBZIM4ycVh6ja+VITjr3rd0p98YGafqNkJIjgVvGZEonDTExyB1OAKu/avPh2k9qq6nA0LkntTLLEqnJwR3rZGLGiFQ3XcSfyrkfG8SpcIyD5j1rrsOHIH51xvikmedsc7aqD1CxzLMTjFKVOQaYMhsVO3QV03MmV2GDSgmiQHdTQaZIEmpIyRTQc9aEOG9qBpkzfOuagYEHFWFOeAOKikHze9ShsjxxSDrTiKSqJAe/FKOeKSgdaAHLmnmmjk0/qKktMTNMfinEEdqaxyaBsepBAp4zUQOBUiHJxSYC4yea7/4LP5Pjiy9CTXCqhyCRxXafCthH4208g/xVnN6HTR+I+vLtcOD7CqzEVbvB8qkd1H8qzIny5BrkPVjMsx9cVZtP9YaqZwc0+CT9+B60R3NJ6xOH+PSM+gwMM7Aefzq58OZYH8K2wtyCAPmx2rovHekLrnhm4t9vzhcrXi/w0199C1ObTtRYpEWx83auDMqMqkdDnoNJ6ntDEBv9mlJ4yK8+8X+M4Ent7XTZQ7M3LCu5tnZrSFmGSVBNfN1KMqavI7eZPY4z4z4PhhT6/41Q+CWqwaT4dvbq8kCRKAeavfGL5vCx46dPzrxC2vLs2gsoHIjlOCo719Dls+Wlc5K0bs9M8WfF67uZpYNJUrEeA471y3hPw9qHirW0ubwOY9253au98DfDWzSziu9VHmSOMhfSvRrGxt9PiENnGqJ7Cs8ZmaV4oVLD9Saxt0s7OK3hHyRjFSnHU9uaQZzg1neItSi0vSJ7iVwuF4zXz0L1qh1v3UeHfFa+W/8W+SnIVgtWvF/w+vNN0m21Wy3SKy7mUDpWN4VtZvE/jmJtpdWkJP4V9TtbxG1W0kUNFsCkEe1faYah+7SZ5lWpaWh8/8Aw5+ITWRTT9UY+XnAZu1e1W08N1Astu4dGGcivLviR8LiPM1HQxkfeaMcVx/g3xnf+GrsWl7vMIOCrdq8nH5bzXlE6KNe+jPodcdDSXFvBeQNBcxq8bDBBrP0HWbTWbVZrOVW3Dp6VqbecGvn1z0ZHU7SR4746+GbwM99ohO0fNsXtVHwN8R9S8N3IstXDyQKcfN2r3JTjgjKnqDXEeOvAVpraNPaqI7nGcAda9vB5ly6SOapRTPQvD3iHT9dtVnsZlZiPu1o3V0tjay3E3CIpNfJkF3rXgjV+GkXY3Tsa9lh8Zr4u8B3YhOLxU+ZR1r6KnilONzhnRcWeWeLNTvvHvjL7NAzeTvwFHQCvdfA/hm28NaVHHFGPPYfMcV4Z8Ir6Kz8XYu8AlyMntX0oh3bdpyCMg185muIneyOynFJDwDuzTz14qOSWOFQZHCj3NPVgyhgcg968TV7mpIOI39Qpr5nvl+3fE7a4yPNFfS8v+olI/uH+VfNemyRp8STPcELGkhJNexli94yn8J9XwJ5dhbxjCqEHt2rD1zxVpHh6CSS6ukMqA4QHOa8b8f/ABWvL+5/s/w+GEagLuXnNYGj/D3xH4jlW41J5I4mOSWOc19FUxUaaOKNC+rKl3PdfEHx+Jo4yYS/HpgV9JWFqLHT4LZeiKBXPeC/B1j4WtgIVD3BHL4rplJJOea+bx2J9qzrSsrDl6jFeC/H6+EusW1ojZYHBAr3S6uEtbaWeU7URSSTXzVmTxn8T1CAyReZ+WKMupOUrilKyMiW11LwpqFnfmNlzzu9RX0T4H8W2fiTTYmWRRcAfMtavivwdZa9oC2MkaiREAVsdDivm/U9O1v4da8XUSCNW4YdCK9bF4JyRnTqqWh9RMflpoYjJxx6VxPgHx3ZeI7RI5XEd4BypPWu17fWvnalJ0mbHB/EbwJbeIbSS4tkCXoGRgda8t8H+K9X8Bax9ivw7WobDI3avo057Vx/jvwbaeIrZmCBboD5WA6134TGum1cTipaM7Xw9rtnrlgl1ZSKVYZKg9KTWdPW5jMqjDDtXzVo2s6t8PfEAhl3+TuwUPQivpbw7qsOt6TBeQEbJBX09GvGtE4KlJ0ndGBAnlkqeop5+/VnVIhBdkjoarORjjrXZCooI4a9GVWV0IfvU9DTAR360qkbq55y5nc76NP2cbFq35mWvmT9qO8EviW3t1bIjzx+FfTdr/rc+gJr47+Ot/8AbvHt0A24IcCiG5NV6HnRHIpyoc0HjrT1bArXU5kK5AUAdajOcinY5oAJYAdaRTHIpbpVyHbCNx+9TcLFED/FVSSUsTmgQssrSSZc5FRM+489KU9N1Rg5NUkJseCCcVaiJjBHrVWMEmrLYGM0mSSxAZz3NSSxER/MOTVaFsyj0qxe3gdgF6CmhorvEypu9Krud+PWrkkwZMMOtVu+e1MDQ0e7Nrcxk/drqo54ZJhdIwDqK4qMZI29quws6htxPNYSV2dMJWQXtw91eSTOSSTzTQTjmoU5Y9qnTlgKpKyJvdmvo8XmHJFddolvm5jVR95gK57S4/LjXHU16D4KszdalaqBn5qxmzZbHtUdhHY6JYxqoDuBmu/Miab4deUgLtT+lclraqlzYQgdAKh+L+rtY+FFtbY/v5wAAKxJmY3wztDrPi251SQ7kib5TXc69cGPVNy8AdazPhBpT6Z4dWWYfvZRk1V8aX62v2mV25UVnN6Dirs8W/aJ8Wme6t7S2fEkWckVwGheOZYrbZegsy9D61m+KLqXxF4guGiy2G4rAkQwOY2HzDrWyppx1D2ji9D6cvsw6pBIvAzXaDJiVj6CuS1dAXjYdQa6qM/6JH9K82DLaKuqA+Rn2ry3xSuZT9a9RvfngIrzrxLDl2OK1i9SkjH0qcRsATXUQlZYuK5TTo0MnzcV1FpGMDYa1uFjm/EliCpYLXJq3kvjpXqGo2vmwNu5rzLxJA1rL5g4XNdEJXRhOI+4uEht2dsZIrnLaz+0PLLdDAfpmnQztf3iKM+UPve9bd5H5iBVG0KOKpuxNjzPVoVgvXVOmeKYOUzWh4nj8u7GKzYWymK6o6pHPLcY/wA3GOaiwc1Z28HjmocDmtCRuCKReWFTogZeaaF2nFADmO3GKGOTxT5F+TdUWaljGEUhqRgcZqM9aaEJQOtFHSmMfH1qUVX3Y6VKjZHvUsaHUxlqTBprDHWkmUR4NPTqKM1KsZK5xQ2UkWoGDYBHFdb8NoSvjSxYcjdXEwttODXZ/Debb4rsyT/FWM9EdFJan17cOCiD/ZH8qzIv9catM+VT/dH8qpOdkmRXOlc63OzLjEAc0wMBIMUzduAIqKQmlLRnoU7Sib8Em+MY5B6ivMPiP8PDq0v2zSRsuG+8BxXcWt15TYPStaOYSgMvPtWitNanDVg6bufKd1ot7oHiC3ttRBD7xjJzX0ZZfNZ2/ptH8q4j44aFJcRwataoS8Jy2BWX4V+JlqtlHb6l8kqDGTXiZnhpT+FG9CorG98YAD4Xb3rw/QykOoW0kn3A/P5133xK8a22taetlYfMD1IqingO8m8FpqcaHzANwXv1rXBUJRpcrJqTVz3LT2WTT7d4WDIVHT6VYAJGRXiPgT4hyaPF9g1NWMacAntXW33xU06GIm2QO+OOa8XE4Cq6h0QqpI7+4litIGluJAiqM5JrwX4n+L5NdvvsOnkm3U7eP4qpeJPGWr+J5hbwB9jHAVa7z4W/DFlkj1TW15HzLG1etl+XezalI5q9fSyNz4LeDzo+m/2leJi5mGQCOlel9zu705gFVUTCoowAKTOK+ihHlVjzpSuwJ5IIBQ9jXnXxC+HNrrsUl1YgRXeM4A616KTxSDI5pTgpDUrHynYX+r+CtZCSeYmxsFT0Ne6eDfGVhr8CAyBLnHKnvWj408HWXiezYSxqtyB8rAV8+a5oeseCdS3kOEVvlcV4+Ny6NRXR2Uq9tz6abg5pUJyM9DXmfw/+IsGpRpaak4SccBj3r0lSrgMrAr2INfL1sPOjK1jtjJS1MDxr4dtNZ0idnjUTKpKtivHfhPI9r4yfTgcxSllYV67488R22jaLMGmXz3GAteV/BGym1Lxt9tCEorEk+le7lSnJe8cuIkkZ3j3Q7vwr4okmiRljLblYV6X4P+KOn/2Wiam+ydFx9a9K8V+GrDxJZNb3cYMmMBq8Y1f4K3du8ktrcExrk4xXoYnAqpqzmp10JfeMrjxX4qt7WzZo7QNwAete5QxiK1hTuFFfNHw8RLHxvHBKcMjY5r6YdiyJtORivnsdTVNpJHZB3QXrlNOmYf3D/KvlXVJidXvZAcEsa+nNeuVttBundgpCHGa+X4IJdSubxoVLkMTxW+Xxa1JkeofA3wzbXXmapeKJHB+QHtXtjNgYQBVHoK8K+CfiyCwnfS71xGWOFJr3EPHJgo6kHkYNTjHNMlDlOT60p+UEk4A7mql9qllp0JlubhEwPWvH/iD8Vg6vZaKclvlMgrmo4edRg3Ys/GTx0sdu2k6bJmRvlcrWv8AfCD2Fmdav4/30vKAjpXGfCz4eXniHU01fXAwtQ24Bv4q+kYYo7eBIIFCxIMDFfVYDCezWpxV6yeiJGOWOOM1k+INAsfEVlJbX8SsCMA45FaucDAoOOMV6koKSscam07o+WPGvgvVfAuqi7sC5tg2Vde1ej/Db4gw63ElnqEgS8Axz/FXq2q2Ftq1pJbXsSvGwxzXzh8Rvh5f+Fb1tU0fe1qDu+X+GvGxuAU1dHfRrqWjPoAkfn0pCOPavKfhh8SYtSiTT9Yfy7gfKHbvXqhbgMpBU9wa+YrUZUpWOrc88+M2jW154akvmRVnh6NWj+z7cNP4Q2liyp0z9a5X45+JI4tLXR7Rw88xwwHbmu8+C+kSaP4LtkmXEsoyQa+iymMuW7MMQ1y2NvxMdskZHU1kBzkZrS8TPm4RB1FZfcV689zOnH3bkoNSIOajUZGali61KKZLG+y3uZCcbUP8AKvh/x3P9q8YX8pORvPNfZ3ie5+w+FtQnzghOtfDWozNcahczMc7nPP41pE5qupTfluKci5IFOhiLMTUkibBwKu5ikKxAHHWpF2ou7+KoAccmmFi2fSkDHzOXOagwTTs56UdKaRDYPwmKiUZNPkOelInAOapCJIzk8daVnJOOppsI+epFXDHNIAU+WvuaiJ+b605zuPHTtSeW33jTAcDnrVi1UTPgnGKq9akjBX5lOKTKNKK2SNWbOarvOWJHSmIz7c5ODQUGM1n1NE9B0QJNX7OLfKvFV7NN3JHFbFhGAQSOKJOxcI3NW1jPyAV6X8PrqGwvo7mfolcBpFu13cBU7V6f4E0aO+n2zn5V61zTZ0W0PQZNbi1TUY7iIEpGOOK4/X9Zm17xXbpcxsLSFuOOK9HsNPs7GIpFGM4qzYWGnSMxMKl274rllKwWOh0i8tjp8XksFjVen4V8+/G7xUUvriztn5bjivY7m3Rd6wEqAOgr5W+KV0k3jOaGM5VDyaVJ88tRPRHHWF82nXEjnl271Wmf7RK0rdWo1KMyXrCMZPoKlS1YxrvGD6V33SRzPVn09f8AzbfrXTRY+yJj0rmroElfrXUWwH2VB7V5EDrZRuv9URXGa/Dujc4rtb7KISK5jWkVrd81rHcEcJApExx610WnzhFwTzXNh1huG+bjNbWneZdELDGcetavYDZe4V0Ic4GK4nxTYm7gdYx8vrXaLpTE5nfI9Kbf2KNbsqr2ohOzFJHjulJHaylGHINbjKsq5XvWfrdm1nqDZGAT1q1Zt8vJ4rpWpgzhvG8BjuEYdK560G4nFdl48iHlK4HSuRsAMk1109jmnuSsAOtRNGMHFLM2W9qRWrZIkRQAKYw608YzStgniiwg6x4qD+PAqUEg+1NxlwRUMokuBtjFVD1q7cn5RVNsUIBKMZpKcvAOaYDe9PTrTKcp5FJgizG3IzUl0g2giqucEVamIMQNQWisF5FalkoKgEcVRSMsm4dK09PCyJtJwamb0NIkF9ZmM71HBrT8FSmHxLZMTj5xUiASgxOKi06E2mu2rHpvH86y5ro3gtT7EHMELeqD+VVJ+uatWxD6ZbOO6D+VV5Fy1RTaNaqY2N8LilJzTcYNFZ1Nz0cI/d1FqxZXJhfDHg1VzTS3OalSsddSmpqzOhureDULZ45FDxuMEGvMNc+EFleXRms5vKLnOAOldzaX3lcMeK2ILuKXBVhn0rVcstzy50ZU3oeY6D8ILW0nSS8n8wKc4Ir1BLSGGyWzjUeSBjGKmDZ6VyXxJ8YQ+E9M3KQ1zIPkFWkonO7yZkeKPhhp+pytPbFIZW61h2XwTDyAzXasvpXBv4q8XauzXMDyiMnIAFTQeM/F9gR5jylR/s1g6tO+ppySse7+Gfh5pHh5Q8USyTD+I1077h8oGF9AK+dIPix4igP7xXYfSrsfxl1JR+9tyT6VtCtBEOnJnvTA56U0ivEovjVIAPNtD+dXYfjXbYHm2uPfNaqrEzdNnsHQjNO615tp3xf0W5lC3A8sHvXe6Tqtnq0AlsZVkU+hq1NPYhwaLtUNa0iy1qzkt9RhV1YYye1aHQ05F3/7tNxuTex82eOvhpqOgXD3elBpLbORt7Viaf8AEHXtNtjbEyEjgZFfV0otyhjnkjKnjDEVg3fgfw9fy+c1rEznn5Wrjq4WFTdG0a0kj5ltrLX/ABrqiqVlfeeWPAFfTHw38IW/hPR0iUBrpx+8bFbel6PY6RGFsrdEz7VoRrkkg5relQjTWhlUquQ8jLU4oXRk/hYEUgFSLz3xXQ0jFHzL8T/CupeHfEj6np8btCzbgyjpS6X8XtTtbdYbi3eRhxuIxX0vPbQXcRS6iV09CM1hz+BfDlwxZ7BNx615tfAxqu7R1QxLirHzr4i8e674oVbO1hkVH4wB1r1v4OeABpWkSXGrxg3FyPut/DXdaZ4U0bTJA9nZIrjuea3GGeAMKPStKOCjT0JqYlvY+dviV8Lb6x1B9Q0AM8RO7avG2uQg17xnp6/Zl87jgfLX1uBnKsAV96zNXk0XS4Tc6gsKKO5Ap1cJB6yFCvI+X4dD8YeKZwJVmKsecnFeq+Avg1b2Ukd1rh82UchD2rTuvi54csJWS1RHAPYYq5pPxi0C/mEcriEnjJzSpU6UNhzlUkeiQRwwW6QWyBIlGAAMU4g1DY3ttqFss9lKssbDIINTDJ4rui1bQ4pJ31Ac0AU5UyMnhfWmXE0NtC088ipGgySTTbS3BJsCQV56fyqG4hju4XhnQSROMEEV59qvxi0K0vDbx4kCnBYZrtvD2s2XiLT1u9PkDAjkDtWanGehbjKOp4d8TvhVNY3MmqeHdxTO4xrxiuU0/wCIPiPTbP7AySySD5QxXpX1cAGVlkAKnggis1vCuitcfaHsUMvXOK5K+BjN3OiGI5dGeDfDf4f6n4l1pdc8SBhCG3BW/ir6GCx20ICALGi4A9KmVY4Itsaqka9AOK5vX9VEgMEBz64raEI0o2RXvVZGXqExub1nzkZoA5BHNRRDCg9+9TxDeQB3rOUup1OPKrFmKBngZlHSokO0HPWti2jEdswYdRWLKCJDj1qKU+ZmTOV+MN79j+H92c4Mgx+tfHcUfmb2Pcmvp39pS8EHhe3tkbmTtXzHCGwM/jXT0MJaj9qotRMC446Vee1YoGzTI0GzFSpENGW4O6kxzU9wuHqAg9q1TuYyBBzTJOGp5Upz2qM5Y5qyGKoB601uDgUE7aQc0CJoBk1JGhaUio4DgnFPjlIkyKBk6wDzlHrWxq1pFDpasmN2KxnyPm7+tNlupZV2M5K+lAECDPWp8htqimJ+tLuxUspFl5w6LGq4x3oCkqB61DbKXlArWFqVwxHAqWaRQ+ODy4EAHJrWtofkUDkntVO2zM4wMoK6rw/pz3Uu5RlVrGbOiCNHRoRpelvcOPnb7orpPDGsSadLHzy5rL1WWOFbdZl/d81lzXBW6WVD8meBWUtTQ+i7W4EunLKDmRxxWza2y2On+ZK3zt2rz/wJqq3FtE8xARByCa761D6vKGTmBay5LmcnYdIYrTSLq7uXCqEJye3FfHl+q6x4kv7rdldxwa94/aD8TNpmif2RZviWUYYjtXzfZzSW8bkH5m6mrhTtqQ3cZZYtb55ZRuGcCvUPDHw5k1nS49QmfZ53IGK810i3k1DVLaBVLs7jIH1r640rSHsNFs4FXhU6U5sIo5i5b50HvXUW3/Hun0rlZ+Zk+tdbaY8lfpXnR3N2Ur9d4K1yeuWz+Ww3YFdhd4ya5vWvmRsVonqNHnAtlF8Q3PNdjpckcUIwAMVy0gxfsfetyyfgYFaNiZ0Sy+YB70joCMd6r27Y4q3GhyMc1MdwZwXjjS90fmoORXJ2eVwD+deta5aC4tWXbk4rza7tDDKygd664vQykjmvG0avYZ6157ASp4r0vxan/EsPHavN4UzKRXbSehyzWo9F35HepJoDGoJ71IsZWVQKt3yhoRgc10JGTMnr0pB161Ki5NNVMvzSsA3rSxj5xSOpRqevy/MazZSEuT0qqetSyNk1CaSGJSmkxT4x3qiRuDSr1qbGegqORcHIoaAQ8sMVKWyAKjPQGpIEMkqqKlmkTXsIR9jYv3qDy2imEi525rbEKjS8j7wp1tbpNbYxkmuVz1N1EWPa0aSLyaWVd13bSjqHH86qweZZzeXKvyE9a1XiG+Jxyu4HP41jJ22N4H1PojCbQLQjk7B/KnOmDVTwbJ5nhu2I5+Wr82QCazpy1O+MFJFVhjmo2NSSNxUDnjiliJ8qubRtBCMTTCfWlU5NI9c1Ctzm9KrzCEgjFS2zMJVCnvUFT2ILXKYrpT1NKyXLqdbBgxj6V87/ABld9R8cQ2rE+WjAAV9CxHoBxmvn34wQmy8axXO4FCw5FbVW+TQ8aKXMer+HNOtLDRreNYkzt9KtzWNlMMPbIc+1VNAvYL/SLd4ZVJKjIzWiIiejD86+UrTqKbO+KVjOk8OaRKDvtEqjN4K0OXO61UfjXRGM4PNN8tqSr1ENxizkZvh3oUg4hAqlL8MNIkPygAV3e00YNP65URPs4nmGr/COBrd2sZ8OBkDFcf4R1jUfB3idbaeRvKDbWQmvoa3yzcdK8B+LyRQ+MFMWAxcZxXp5fipzlZmNamrH0vaSLd2sNxF91wDXCfFD4gw+GYTbWTB7xh2/hrf0G7Np4DhuX+8kR/lXzi0M/jHxwVlJKO/P0Fe7WrckLnBCnzSGya54q8Q3DTQyTMCcjAxViy8U+LPD0yNK8oC9QRnNfQmh6JZaLp8UFtCg2rySKNU0ew1SJkurdGJ9sV4Dze0rHb9XVjj/AAZ8YLW+KW+tL5Uh43mvWrC8tb6BZrOZZEbpg14L4o+FR2vNpLdOdgrk9M1vxH4JvlVxKIweVPINephsxjUOarhux9X/AMWD+FOArhvAPxF0/wASwpBMyxXeOVPeu6PUD/Jr1IyUldHFKDjuO6UoPNN47CnIDxgVRA8E5pwNNCn0pyg5qiZCSOIonkf7qgk18r/E3xJqHi7xUdPsnbyVbaFU9a+mfFcvkeG72QHBCHn8K+YvhLD9t8fGSUbiJG615+Nq8kW0dOGhfU7Xwz8HoWtI5NUlLSMMlSOlO8QfB+2FpJJp0pEijIAr2SRsMAOgFIxG1vTBr5d4ybluegkeAfCfxPfeGfFC6PfSsbdm2lWPSvpPUr+106yN7dShIQu7Jr5P8UHb8T9sPXzB0ru/jnrd3DpGn6ckhUSKA3v0r6PD12qd2clSkpSHeLPi9fXVw9roELFAcB15rjbrxH4o8QSx6bcTyRpKcFcYr1H4SeE9PtfD8F5JGs1xKMkkdKi+IOlQ6frdjqEMYRd3zYFedWx75nE2hSitDLg+DMK6UZJ7nfdldwGOlYvwt1a78K+NjpF1I3kSNtKmveLabzLaGQchlHP4V4X8VIVsPH9hcw4VpHHI/Cs8HipurYJJSTTPo+RcpvXuM1z9x4l8qR4wmWXjNbenyGTTbdjzujH8q4HVht1OZfevo6k3ynLQpKU9Sze61cXQK/cFZ6tk88k96ZSjg5rn5nI9ONKMVoTq20gdq1tLj80liOKzLXBbDDNb1ltMeF4FZ1X7plUJrlikJXrmsWYNvUDrmtG5l3y7B2qFY986kUsMupzSPn39pm68zUrC0DfdzkV4rcWxj2kCvUPjxP8AbPiC0S8pFj+VcjLahsJjgitpTsyLXKVmnnQDHaq13bGNsr0q1bA2k5Rh8p6Vaki84EY4NQnqQ0c3fwZi3oOKzlHPvXQ3MeyN4nH0rn3GHOOma6YO5hNFqeHNuCorOfggCtVLhfJKnrWZKMsTWxm0RuueaAvHvTyMAUgPNMkkhA2tmmxDdJTohlDSRnYKQy3ISQEAquseXxjmprRGnclBnAqawQvI8jDhaB7kE0fl4z1PSmqN3vTrlvNnPoOlPQAADrUsoktFAkBxXbTaJNF4VbUZ1KK+Nme/NYPhqwSa5WS5O2GP5iTW7rviibXDFYQr5dlDwqjvWTZtFEFjCsdonGWNeh+FoDb6QzlPnkwBXJ6bYNJJDGFyDXoEZisVIbHlW6Et9ccVi9WbrRHLeMb2GPUIrEkFouSfrWPM7P8AcGUri9R1Sa/1u5vHY/M2PwFdj4Yu0vV8t+AOKtxsiFK7O58KTu2neXE+Ca9Y8O+JIND8PObuQeaqnArwhp20diYn46iqF54gmuy7TuSvpnFY9S5JNE3xF1/+2Lm4vLg7nY/KDXAQkynCjgngVe1W4a9uCR91e1a/gXQn1TVIUAzGpyTVN8qM+W7sd78FPDEK6ul/qQAC8oCK+krGIXgZkGYxwteYaRpSDUIIojtCYzivY9Ei8qzVVGMDmsYy5mOWh4hJzcRD3rsbVf3S/SuPXDX0Y75rsouIwPauKJtIztRPznFYGpDMbetbup/e4rBvmBjarW4ROFvVC3ZI65q/p7EkCquoL/pB9asWBwwrV7FNG/BHuxzWhEXUYHIqjaMDitOHAGalEsiuNrIdwxkVwOvRBLhivTNehXEW5Ca4nxHbEbj3rWEiGjg/FgB0tsV5rEpD7sd69H8UZFg/0rzIysHwD3r0aLujkqoubj5wA61auVk8stj5apRfO6k9av3UsqQYHK11owZmxZ8willG08VNZEZJYc0XIG4EdKGIqSNxjvTST5dK5GeKZI+RismWiFutJQaXafSkDEp6cCmGgGqQi0g7iopM5oV2UdKazk0MQpbI6VpaFbedPnFZagscV0/hZQJORWNR2RtDc0fKaOJo3+6afpS/vth6Vd1JNsKkD61V035bwA8ZrglI7IrQuajZCaLGPm7GsyEyW48qXO3Iwa6gqvyljVe5topFJxyKhyLSPevhzKJfCdqwOeK3Jvumub+FIH/CKQjOQM/zrqZUwD6URO+i9DNfkGomp8pK5qu8mATUV4e0jY2nG6Fj6mleqqTjfg1aT5uaihhvZrUVFWY0Lk4rV0WD5y7DpWeV4rf0VP3Ge9dMFqaYmVonNfErxMvhnQ2mRgLhxhK+dbu51nxLK91Mry5ORxXoPx+lebWrK158vOMZrvPBOlWll4ctVEKbivJIrDF4pUInn0qbkzwOzvNe0pdsDTIB2wa1IfGviOADM0nH+zXv72FjKMPbR/XFQSaFpUn3rVDXk/2hSnvE6fZSR4vB8StdixvLN+FaNv8AFfUUA82EtXpsnhTRZRzaKKqSeBdCk/5dgPxp/WcO+gckziYvi2+R5lt+tXYfi5bD/WQYP1rcm+G+hyE4i2/nWfN8KtLkPySbR9KOfCvcHGaIZ/i9ZLbv5MH7zHBzXlt1qj694kju718BnB5+tent8JLIn5bnj6Vz3i34YXGm2L3Vg5kVOSAMYrpw9XDxlaJlOMmj2u7aK68BmKxcOPK/h+leE/Dm9t9M8Xsbxgnzkc1e+DPiyez1b+xtRkLW83ygN2rV+JPw5u7e9l1HSQXR/mwvavTrQ9rCyOaD5Hqezo6TxrJEwdWGRg0Zwf6V84eHPHus+HJhb3m9o1OCrV674a+IOl6yEWRxFMeoNfL4nATpu6R3QqKSO1Xr1wKo61oen61bPFeQK2RwcdKuRSRyrujcMp7g1IORnoorkpynCWhTsfOHivSLjwR4lhmtZCE3grj0r6Z8L6n/AGtoFpdDlmXmvnv4t3P9q+KobW3/AHmxsHFe9+AbJrDwzarJ8gRMnNfZZfUk4e8eZikuht3t3BYWj3F24jjUZJNeTeIPjRHBdtBpNt5wU43A9a5/4zeOX1G/Okaa58lTtbb3rQ+F/wAPoHtEv9Vj3s/IB7UYzGqkTRoXV2OsPjVcxzD7fZMIz1ya9W8I+LtL8T24a0mVZe6ZrB1jwJoup2piFssbY4YV4drVlqHw68TRvDI4j3fKR0IrLDZkqjsOrhlbQ+k/iJIY/Bt+eny14D8AbfzfFNxKRnax/rXrWva+mu/CSa+UjcyDNecfs8RZ1K9k96MyqXgPDRsrHujrhyaR1zG/ptP8qc/3qbOf9GkC/eKkCvlI/EdR8yyoLn4srk8ebXf/ALROjuLWwvoxmNVGSO3SvPPFGl6xpXiabUUt3zv3KwFbGs/Eq61zw82k6tbknAAc9sV9LSqRdNIylB810eq/CDUkufCkCbhuQc1L8WWiHhl5mIEiYK8+9eEeGPF994cDLasWjPQVpXWp+I/HlwlpCjGNjyAa4HhJSqXNLJanf+Evihp1voYTUX2yxDA96461mu/iT4/gngiYWcT5Ddq6Pw98D55RG+qzlVPJXFeweFfCum+GbMQabCoz1bua9bC4FQfMzkq1ktEbUIFvapGOkaAZ/CvP9Sk8zUJXHc12PiG7WxsSAfmbtXBB9xZu5Nd1V20LwkXuLk7qdmmgg/WlrJHoFq0PzVqRStGOKyrT71aWQFyavlujnqEqHcS3erFt912HZSf0qorAKamjk2adPITjCNz+FOMeU5ah8qeO5heeO9QlPIVhWbEpkY460zUrkXHiHUJeu5zj35q9YMEAyuWrCb1Etitc6b5iZI+YUW23ytmPnFbQ3zZAGBWffWv2b96vI7ikmRIxNZtvMi3oMHvXJXCAORXf3Efmwll5BHSuL1aExzZxXTSZlMzimelREY4NaMQUxc9apN/rCDXSjmZWdjuxTQTnirExUDGKgK9xVCJ4iShFN7+1FuCcgGlMbBuaQHa+BdIjnEju4yyn5fwrnLpvIuriFBtAbmptA1CSzutwY4xjFV5Fae+fYpLOelSXEgjjMsuxBuJ6Vde28hVRuWPatazsk0/Yhw90/Qf3aI9OmuNZW3AJIPLYqWzRInaVbbSBEOS/WrfhPSzLN5xXKjoPSrGr6A9tcxQq29z2ruPDWlpZ28UbL8x5as2zVE2kWP2UCZx1+6Kx/HN62naPOjHEtz/Su4t40muuQBFHXk/xTv1utZ8uM/u04qYx1HKWhwsaBQe4PWuh8J5a6KqcAVz5JzgD5a63w1pM4t2uJW8qHsTVz2M4bli4uZJ7l42JfHSqOqAQxrjqeoq1LO0V7G9uuVzgn1q9qGmC9uY5IDuEnVQOlYXN2cxDGwjHHDGvaPh3p66XpSzuo3uOteW3kK22qRQKOFIyK9j0MiRLW1i5BAyKwrSLgjs/C6vJe72GQx4r12xUrbqAO1ef+HrJYbqMAZrpfEWuJosduHODJmppaGVQ8kt0LarF9a60krge1c3pKCXVRjoK6STqa5Im8jOv+a529Y/MK6C+OBXO3OWcmtYsqKOY1AHzScUWvBFS6gp8w1DCdpFajZu2Z4GK1IG4ArHtJAFGa1beSNh1qWQy5I4EZzXL60pmDYGa6C4wVwDWbdQqEI6mmmSeX+MLfbp78dq8hkGJiB617l42iH9nS49K8SI/0hvrXpYd3RyVhwjcYYVZmmfy9r9DS3BxGuOlNvDuhBxXYmcthtrgMN3FS3fCgDvVe1QtyTgUy8lHQHIqWykiB+MioDyaUncfSnCImpSuMRFBNTEU1U2kVKFJqkiWV3A7dajwasOh9Kh6EUmgJNw2gGmcZ4p4Hr0puOeKktEidRxW1oc2y4UZrEXgc1oaW3+koR61nNXRpA769Uf2fk96hisGe2EqfeFRy3Ia1WN+9dDoqCSzVV5BrgmrHZEy7J2Y7JDyKttD8vy81Jd2e2TcgxUkKkp8w6Vg2aI9d+E5H/CNqmeV/wAa7CYfKRXGfCY/8SmZfTFdpN0NXFnZSMm5XvWbNk5Fal10NZkn3qq+p2x1RRUESe9acDcCqbR5kGK0Y4gFFauWgWSY8cit/RTiDA61z7HkDpWtok45QnntU03qY4lNwPIPj1aPFrdrdY+TOc12XgzVLe/0K3Ecy71GCM1tfEPw7F4k0Z4AMTAfIa+dr7T/ABD4XumRUlVc8Ec1zY7B+3icdCtybn0egz0YH8adtIr51tfHGuWq4aSTj1WtO3+KGqRABwW+teG8qmtjr+sJnu/QZPSkBrxeP4sXIGJIM++atwfFkceZb/rUf2bVQe3ievjJo5BHvXlS/FqDp5HP1ru/CestrliLkxGNT096xrYWdJXkWqikbYPPPSiVRNBKr8qVOVP0pSOKh1OZLPSbmeQ7QqGuejf2isOWx84AfZPiOqW/yqJeAK+tLUmSxhWUA5QcH6V8qeBrSTXPiJG4XcpkJNfWCKEWNAOigV95hV7qTPGrPU4/xZ8PtI8QRMRGsdwejgV4p4n+G+teH5mltA80Q5BXivp5VGTzQyB1KyIrD3FaToRmRGq0fK/h7x3rGgziO48xkXqrCuv1H4wmWwaK1tyJnGM5r1XX/AWia2pMtqqSH+IVhaR8G9Gt7xJZsOgOdprz55bByvY3WJ0OM+EvhS68R6yNY1JWEIbcNw613Xxg8bQ6BpbabYSAXTLt+U/dq7438YaT4H0drPTthuQuERe1eB6Pp2p+O/E3nSh3SRssx6AVpKUcPCxCi5u7Nv4V+FpvEWt/b70MbdG3Ekfer6NjjWCNIoQFRRjArN8OaRBoWlRWdsoAUcnFaQOWr5TGYn2sjuhGyJY87sjmvGv2iJYGis41x5wz9a9cvLqOwspbmdgqICcmvm3XLy58eeOkgtwWjL4GOwFdOXUpSldGdRpHaaJ5tt8FZxKTtcfLn61N+zvDlb5wO4rf+KdmmgfDGOxiABCis/8AZ8i2aPcyEctivVzD3YWZhR1uz1VvvmjNB60g618zfU6RtxbW10myeFGB65FcprPw80XUgxEIic9xXXngijd2q415x2A8J8R/Ca9tVeTTW82Mc7cVzGi61rngjUQwt2UKeQV6/jX0+CSRjp6Vnaxomn6tA0d5bo2RjpXdQzBxfvE2T3M34ffFLTvEwjtbki3uzxtPc138w5AX0yK+UvHfh5/BPiG3urJyImfKkcYr6X8KXran4asrt+XZOtfUYPEe2jc8/EUlB3RyviaeWa/KSE7V6Csk8dK3fFqgX+4DGaw8Zqqm56GHsoIaGNODnOKNtTW1u00gCiiMTWUki3Zrxk1ZJLEAdKVYfLABp30FbqFjjnO7HqCVNVfFc5sfB97OvBC4/Or8Kbs+1ZHxKOzwZMg6tjj8a5alVJ2Rm1c+atI0rzw88o+Z2J/WtL+zzAQwGVFbNjB5UAAWrITf8u2uZyuNrQyowrxnYPmqpcw+bGysK0pLY2024fdNV7hc5K9KqMjORzFqfKne3m4x92sDxVbGNgQODXS6zblWE6D7tZHiGRbjSxIPvCuim9TKRyCMRxUMnEhNSKpPNOlTdg12xOaRWmG5elQkHOBV1IGlYKp4qBl2z7SOlUIbAjtKEiGWbpVi7jmgl8u4Qg0zeY51aLqOhrTGpPcpi7QOx4DVLAy04KqoJJOABXb2enRaDpK3l0A13KPkQ9RWh4R8HWy2w1a7nDY5SMirUHh+81XUmursnyVPyjtUNm0YmfoekzT3QuZMtIeT/s11tlBb2XmSbQ1zjtVjYLG0EcC7rh+KrXsy6HpxcnzL2f7q4zis2zVIz4S8F213fNvnJ/dpXT2t2yQqZR/pEv8AD6VieH9NeFTqWtNiRuUQ1rxXdnYXAvdScJn7qmhFPY3o7UiFYd/lmXqa8V+Iti2neIpoC/mAYOa9PvdSFwyz2j/Iehz0rg/F0MFzcRu8/mXLffrWySMHe5zuhwI1wHlXcvWtm71N72dbYPst0/hFZ13cRWNsILXlm+8fSsqBnDYHJY9axmzSJ3uj6fNrF2lpYRl17sB0rvLHwrNoF/BcXvzQYO446Vt/BTTYLPR1mZQZnGcmux8ahRoFzI6j7p5rlctTY+afFtza3PjSWSzI8kMORXrHw+tTNdRzh94AHFeDMD/aEzngFj+HNdd4T8X3ehTZQlkqakbjTsfU+jMX1IFlwBXPeMN+va/cW0LEpaYHHvXn9h8WSljO6R5uGGFOa7/4RI8uky6jqB3XF0cnP1qE7EyM/wAPRbruR+wrclyKzfDK/I7etak54rkNGZN/90461g3HGcVuXx+U4rFueQSK0gaROe1AZY1Rjba3NaF8cMTWV5yF9prZMbNu0ZX4zitRLVWUYNc5FkYMbcVp2d5OhG5dy0NEs3I7f5cGoLq3461etZ0lhH8LehqpfLJtPI/OpSIZwXjaD/iWzY5OK8FY/wClsB617n461CG0s5BPKoYjpXhlxOguzIo4Jr08OtDjr7l6eHfEMHmqJkkQ7StON0DIG9e1MubkOeK67nONlnbHXGarctnvSkFzkCrtraE4JFJK4Edtasw3EVLgHtjFW9hC7VPFQMpXg1oo2JciEjJ4pwGOKcoA601jzQIZOMiqu0luKnmbPSoz8vNRJlIDTlUhc4pYV3HnpU7r8vFJK472Fjg3wFh1p1idkwI6g1c0+PfAwxSaXCHvxE3ANZT2NaWrN21l85lEw4Pf0rpNNWa2Ae2bcnpWJaRiO4a2kHP8Jrf0iGRCCh47ivNqSO9I0UvFkwsq4NTFEZcr0pJIFdfmTj1pgTy+UfAHaseYpI9I+EzEW9zGeoxXcXDAA1558KZx9quUZuTiu8vGxu9K0hqjohLlK8q71JFZkowxHetWAh4TiqM8eWOOtRqpWO6E7q5TUEuOK0kcBORVKFczDNXJSuOK6JL3SYNykMkYY4qOGYxy7kNQzMexqPPNYJtM7fZc0bM6u0u0uIx82GpLqzgulxPEj/UCubimZW+U4rWs76R2ETcn1rqhUT0Z5dfC8uqKt34R0O5z5lomT1rLuPhnoM4JWALmuzBCx75GCgckmuH8UfE7SdIlaKBhNKvHFbNRWpwO5Wk+EGjS8ghR71xPxD8JeHfDNgxinWS8P3VFU9e+LGsan+605WiU8fLzVLw94L1rxPdrd6o0iwk5LN3/AArmrV6cFdlxhJnPeD/Dl1r+qxrHGfJDZJx2r6V0jT4tM0+O1hAG0c1X8PaHZ6DZLBZxruA5atFiSwr5XH432z5VselSpcu4oAPbIrz/AONGuLYaD9ijbEkw7Gu7u7qKws5Li4YKqgnmvm3xTqdz4u8V+XECys+FA9KvK8M6k+Zk15qKseifs7aGWafVpk/3Ca92HLE1g+CNJj0Pw5a2kagPt+ata+1G00u2ae/mWKMc8mvs4JRR49R8z0LY604KSORxXm2s/GLQrMstp+/cfUVxGs/GjULsFNLtjH2BHNEq0Y7gqLZ7vqOp2OmQGW8uUQAZ615H43+MojjktNBXc548wV5uYPFHi653SecysfpXoPhL4RxwtHcaw+49dhrz8RmEILc6KdDucH4c8M61431QXF2ZPKZss7V9EeFvDll4asEt7RBvA+ZsdavWFrb2FutvaRLHEowMCrLEgcGvmsXmDquyOuNOw5iSf50KwX5mOFHemBh1Y4Xua8y+J/j+LTrd9P01wbhuCwPSuXD0XWkNuxj/ABl8bGZjpGmvkk7X210/wK8EHTbRdY1GP/SJOVB7Vx3wi8BXHiLUxrOsK32ZW3Dd/FX0eirFGkMKhYlGABX2WBwapxR5mJrX0R5P+0VNjw7Cvrn+dHwIh2eFS+OWql+0jL/xLbOP1zWx8FF2+DYvU/41w5u7I2w/wnct1rP8RXp03SJrteTGM1oHrXOfECQR+E70t/dr5ujHmnZnU3oc74d+KGm37eXdOIpQcc13VjqFveoHt5kcH0NfKvhTwpqHiq8uE00kPGSeK2JLPxj4Mm3Ok2xT25r2J5XePNAy9ok7M+ns45ppJz6V4f4a+MssZWHWIiSONx4rtNQ+KGippEk0EgacrwlebPA1Iy2L5rnDfG3UV1DxBZ6fB87K+CBXvPg+A2HhSxt2GGVORXg/wy8PXXi7xc+tairC2VtwJ719GylIbbPREXAr6vL6Xs6auceIkpOyOM8VSeZqGB0HWshRzVjUZDcXUknbNQgV0Sd2ddJcsUKFzWrpoRYm/vVlr0q7ZGtaYVXoWclmNKAc0IDk8VIo55rStLkjc5Y7lqFflHqa5P4qTFdLhtweXzxXVW8mZlA5rh/ie3m6rDEDkL2r53nc5tmrVmee28TbelWoYv7wxVlIAAMCnFMCt7iZQu4lZCDWHcgxkjtXRSqScVn3VsJM54qosyaOfnUSZXGQa47XraSBHHPlmu2u4vJbI6CsPxBNFJYOhA3YrqpvUymjztepFSOoA4PWmgbWYVIh+U+YK9Gm7o5ZEKMY23LyarOTJIWPU9av2gQzANyDU2pwIrAxDjvVtEGSBlgQK6TSrQStGgjMrnpiszTLCa+uVjhU8nk+lem6Fbw6SnlWkfnXJHLkY21jJ2NYRNfQ9E8q2T7Y5UjkR56VvxT7tsCJhE+9WXaiQB3mbLH+Lpiq13qrKxhs+ZG4LCsrm9rFy7nt7acbMGTsOuKoaheWWkxHUdSAa4P3Iyc1WZYtIt3v9Qk3zEZRDXEu02vaws9258sn5Y6AOv07Upbq3l1vVDshH+piNed+INZuNWv2kZz5QPyj0rp/FFtql3AsNrAI7RB8qhhXDz2V5G+1lx+NUkKUjoNN1G4Nl5CTYSq8k0cWWeTe57VmtD9lgH7z5z2HaooVMrhVyzt0NNske8xlcjPFW7MB7mIEcZFbUHhSVdOa9dt4xnAHSsO3zDdI6jADd6iSdhxaufU/wytdumRAnII/Ktf4mN5fhO7I6Ba5D4WeJoZLRI5iBtGOtbHxW1WJfCUyMwPmDgZrk2Z0I+a7W1a7eVU4OSahRHjkKSKeDwK6HRNLuDA95BwAcmtTToYJFmkvY8YHBIqXMdjJ0mybUL60tLY4kduRX1b4ZsZdL0i3t5DuZVHIFfOnw70aa78SC7tyVjibg44NfSthcMluvmnccdahsTOd0JNloD2NWrkfKaLJPLtgtLcdK57FGJfZVCTyKxp7iIqQwINbl7wDnpWPKgySwFaRLiYV55cp+V+tZVxYtyyMCa2L+BZCcLj0rGmsLkMfKY4rRFMx76W+gOI1x6c1Uj8R6pYkFl3KPWtWbTNRlIAf9Kns/CFxenE8vB7YrQzZQHxIHllLmLaf7wNc/qXxBn+b7PKzZ6DFdpc/DG22hi24d6py+FdA0+FhLDvmxx1rSHL1MZJnietaleanOZbt2PsazOpGeldf4m0eRbxnSPyoM/KK5trbbJ7Cu6m1bQ5J+ZWYbjtXk0qwEMNwxV20RVlyw6VNIRLJjGAK2sZXGQRx5AAy1bEES7MHismJPnBU1oCRlXFaRREmRyxlCxXpVBmJJyK1EYsCG6VVcqSVxzVMSKLHuKilOelSuCxIFSxW5bk1myyiMkc8Gh1yQKuzRd8dKquPnGKhopWJ9oG0DrT5EITJHFMf5SDUgvN6FWXrVrYiT1LmjNnIpYPk1eMjrnpVbSmK3GF6GtS1h/4nMLyetc9XZm9Lc6LWIzb3ME+MEjmun0dVkjUjncOaztesTNagoM7QCKl8OO/2YBu3WvJnqemtjeEZQ57UPbxyqdy4NWoBvQd6cRzjFc12Wka3w9jFvqx2Hg16Dqx22rsDXBeDBs1QH16V3GtkizI9a7sMubQmrLliUNGufM3KTV51GGJ61zemTGK6x2JropXygPata1LldzTBVueNik/7piRUJlYmlmbLVF3x3rNu569KFtRxbNIOtIeOtJuGazaOtEgODmtTRV33GfSsndWr4fcecRnk04fEc2KXuMzPi7rD6N4VkMJKySDAIryPwN4Dm8Ug3t1KRATkk969P+ONm114RLqufL/xrI+DGoxSaCbVGAlTqKyzCrKnC8TyKMU3qb+heBNF0nDLAryj+I10oIRRHGoVR6DFRqWOcjinYPfgV8jVxNWq7M9CMIoAxPA60O6RRmSZgiDkk1n6xr2naNC0l1Ou4Dhc14r438f3mtyNa6eGSDOBt71vhcBUrSu9ialVRWhd+Kvjc6nK2n6cx8lTglf4q3/gj4IZCNZ1CP5zzGGFZnwv+G02o3MWpaypWAHcFbvXv0UUVrAsFsgSNRgAV9jg8KqUbI8qtV5iWNkAd2GAozXzP8UNfv8AxL4qOm28jCBW2hQetfSdwD9gm2/eKH+VfMOkqsfxGU3B/wCWh61ri58kHYmhG71O08O/CGEW0UupzbmYZKkV2mmeBdC0/bstVZh610byFkTB+XaKcnvzXxOJx9WUmrnpxpoW0ihtECW0SIo9BVpWY5LN1qA+9LI0cKZlkVB1yTXFz1KjHypFlWJIFR3d1DaQmS6kWOMckk1xfib4iaXo0TC3ZZrgdga8h1rxNrfjC/WG2WQo5wFXpXo4XL51HdoznNRO2+IHxPXy5LLRTkn5S4rL+Gfw8vfFN+mp6zvW0zuIb+Kuk+HXwgAaO/8AEHzMPmEZr263jit4VgtIwkSjAAFfUYPARpo82viL6ISxtIdPtI7SzQJEgwMVMG5war3V5HabQ7Dc3QVaj5UFupr1YtJWRxyT3Z4V+0jN81jF7muv+DsZTwbb8dRXA/tGSFtatIx0Br0f4WoY/B1nxwRXzebyPQoL3TqT1rjvivJ5fg+69CK7FutcL8ZZNvhGUDuK8LDfGjoZzX7NluN9/N3yK9vu7aC6RkuIUkQ+oFeRfs2wg6XeuRycV6/dXCWse+ThRX3WHS9nqeZWu56HAeJfhFoOshpLZBBMeciuZsPgbsvUN1d77cHkYr2WG+tbhQ0UgBNPe4jjGXmGKHSgwUqi0RBoejWuj2MdlYRhIkHOO9ZnirUhEpt4myfal1bxHFBG0dsctXH3Fy1xIXkOTROSirI6MPQlJ3kBc0qsT+NQ7uat2URmuAqjIFcVWsqcbs9BxshzIyKCwwDVuxwSMd60bi2SWDYOCKoRKYZNpHSpweNjUdjGpHQ1EjATmoJ8KDT/ADfkFQ3MgZa9Cu1OFjlhFpjdMYtcMc8Vw/j+4C68F6k13WnrhiV61514mzc+IpmbkL0ryHR9mrlTepRLDAPaoywI4qZo88DpTDbE/dOKxuBC0ecGs+7BwcCtORZIuTyKpTSKxJYfhWkWSzDuLWWYEqMiuZ1HTC+/e2PavQxMuwgJXNXtm007uOg7V1U3qZSPJpbdlvXRR3qKbcj7HFbGrRNFqxAGDmqdzZyecC/Q16tN6HLMz4x+8G0c1sTRxCBFK5kbtUUMCR8BctXSpp9vY6SLqf5pG6D0pzlYiMbm34e0vT7LRRd3TBSR93vTtLujdSsVTyrFOpPeuZhvEEYNy+Ih0SoL/wAQPJH5NqvlwDqB3rnbudCVjrL2+uNTnMFmwhs16tmo7vX9P0OHyrBRNcY5b0NcLFf3l7KsCSFUPpUmpQNaYSBt8nrRYq5elvJtYuPO1G48uLsKsxRR2Fs+oRXA3H7gxXMRWFxJIr3LFFY1o+Jm8qKC3iOIgOmaaRDkWk1O6uC5a7+Y9sVyuo3txJMweQ4U1btZAkiZzs9Ki1K2L3IaFflboK1UTJyNHwbpi6xfiK4Y7B1NetWfw/0xbfcv3wK4zwbpp0+NJ3Gd/X2r1Czv5ZkWNFLJjhgK0VHmM3VSZi6Uo0KZ7adBNYHhs9q4Tx9p9pDf/atMcG0lOdo/hrvby1uU1L5lLI4PymvKPFDyJqU0RJWNTwlTKNlZlRld3R0WjXclrbwSWrkeoFafjrXZb21toCx6fMua5bQr6NLMqeXHakmafUL5CVJYngV59SNmdsJXR3vhW0nGmxODiI8nNW9QC61qNvpumx53HDkDrVzR7K7tfDu+5+WIj7tdl8ENBjm1SW/lQMin5Ce1clryNm7K52Oi+CItI0WK3gQCQgEt6VeFrdWaKirvFd2VH3SPlrLvlAkBOMHpWtSnZGMZ8zscMxIwFpkuSMU5XBbgYpJWBrjubMzL1Tg1kyjAOK1705BrJlNXFlxKUqDd05qB1496usueagmXA4rVMbZnOX3YWtCykmQfLVUEbua0LUjbTuSyZ3nfjdVK8sU2NI6At61sxpuHtUF58seKaZDPIviJEVsieB+FeXhCxIx1r1j4nc2eBXlzp5UYkHavSw+qOGvuV4rVlY5FNKbQTU32kscEYzSTEeWSDXYkcpWs3xKc1rECUDFZFmMzgGt4IFTdGckVqkRcjdQqYPeqbQ85rUDeav7xee1VpVwDnpRYdzKYAScVaiOeBUDx5kOKs28TMcrzSsPmIrhfkwByaz3jIcdq1rqMquT1FZhLO/NTNaDTFmhZiu2la0fGcfWrqrgLjrUrN8vzLnNTBaBJlDT2MdyuRWtcs4vIJB6isuKI/alZfWtu+MY8gg5fIzWNVaG1JnqNvB5llEzDllrFtY/suoPD0Uniuo02INpUGBztrH1iAxTpLjBryprU9anqi5azGJ9rcL2NaTLlQw71n2oW4jUZ+etK2Rgu0iuaa1NEafhU7dSTNdnrjgW3XtXI+Hl26inHNdRrx/0YV2YL4jLEfAzAj+WdWHTNdJgmFc+lc1a/PcKO2a6hsCMAelduLZhlifMzOlTDUjL3qS4PPvVcMScGuBH062EeoyafJgDJqlPdooIB5rZUJT1RnPFwpaSZZBycA1e0yXyrpMng1l2sokTIqyOoIOMVlODpvUtSjXh7p1GtWSarpU1rKoKyLwK+c7yLVfAWvu6BxEWyCBwRX0Ro96syrG5ww6Ua5oFhrkPlX0Kvnv6VpKnGtGzPGmnRkeW2fxagFuomgHm465rD1z4qX10rR2CGMHjI5rtrn4L6ZLMWhuNiE9MVsaL8KdC010eVBMV9a445XBSvYcsVdHhtjpWv+LLwYSWQMfvHgCvYfBPwttdKCXOqYluBztI6V6RY2VpYw+VYwJGo6YFWMcEsc5616EKMaexzOpKWhFBGFRY4lCRjsBUVzeRRSiIt8xqvqWprChWMgv2rnZpXkbzGbLetVKqo6I3pYSUldnaKcx4HKsMV85fFrQLrQPEf9qWyt5LtuDAdK990O5FxbhG5YUuuaRbazYPaXsQeNhjntROCqxMHelOzPLfCXxK06ayji1JxFKowWPOa2bn4kaFbqSs4YjpxXIa38Frn7SzaVOTGTkLjGKqWvwT1WWRRcXBRO5xXizyaE5XOlYnQ0tZ+L6AMunQ59GzXEX/izxD4gl8qHzWD9lFer6J8FNMttj38/nMOoxivRdD8L6PoqqLGzQEdzzXVRyunT6GU8UeE+EfhNq2tSJPqjNDCeSG5zXu/hXwZpHhu3VbWBTJjliM1uqT0VQqj0qC6v7e0UtNIA3pXpQpQpo5XOdV2RoAbvvYC1maprENhGVDBpOwrmdW8UySlo7T5R0zXPPK0sm+VizetTUrW2OzD4BvWRpyalPfaxG0jHZu4FekxniPHoOK8h3lXDg4wc5r03QbwXlhE4bLAc0qM7vUnHUORaHh37Q9tIutWtwQdhPWu/wDhTqlrdeFbWFJl8xAcqTitz4h+E4PFekNCcLOo+RsdDXz1deGvFHhW8dYElwDwV6V52YYR1djOjUXLY+mi0fXzFA9c15R8c9atV0QWUUqtK/GAa88fVvF0qbAs5J46Gtfwf8Odc8TapFca2jx2oOSWOc152Fy2UZ3ZtKrFLc9M/Z9sHtPCHnupVpvX611vjGYLYbe7Vs6bYw6Xp0VnaqFhjGBiuR8cz5mjgU59a+ktyQsclFe0q3OcWSWPGyRgPrUpuZ3HzysfaoFzgClNYczPZ9nEcODknNPU5qEn1qRTlaznNRV2FrbD2/Wug0a2Mce9xyap6Rp5kfzHHyjpmug2hVAHSvmsyx1/ciJgo5plzCrIXPUVKvFRXj4TA71yZbOftFYxqLQo7yPl7VE/PWnNxUWTu9q+6S93U5bo0LTCQu/oprzK83S388gGcmvR5GMemTP7VwO0b2I6kmvOxTtoZ7spq3OHGKeWCrVpo1kGCMe9VJ4fJOWPymuNMohnbIxio7azV3LydKkVUbnfUyD0YVVwK17Gkdu20CsFV/dyMRitPVZVxsU5aqkkQSzYscEiuinLUiSPKNewNZyB3ouovM2EcUeIGUakSOeazru4kKjBIxXq0paHLONy2Vht1yXGR3qXVNet5LJII03MB1z0rn5HY5Lk1TeQEnaK0auQnYsNM8jHLHHpRvJAXbkd6SI71LHoKReSSeAKOUOYtoCiZQ4B7+lNjeUyggktVbznchV6Vetz5bbnPzURhdhKpZDriaVMPOcsO1ZdxcPPPvkJPp7Vp3GbqTJ4qvNYNGokHK963cEkYqVySF4Tt+X5u5robCw/tJo4bRMyetc5YxkyqgXAz19a9T8LfY9JjaeUgyAcVVON2TVdkZDyzafH9jnHzjHavQ/B2sWn2JRLtEi9zXGNcRXGpyz3aAK/Sq8MU4n863B8kHPFdkYo4XK523jzUWgvLaeOMeUTjjvXE/EnwzLLbw6lbwlEYZNdTr8kN34ftrhuZI2GQfrXZ+KzFqPw1BgVWcIOlcNZ62O2nsj5khtprAiTO41rWOtyW8iu0fzL0OKm0r9/dmGVcAHpXTy6JYzxlGX52HGK8yq7bnfTLNh46GpwpY34CRtxmvoX4VRafDpipZzqxYZOK+a7X4eX93Jus84PTiuq0HTPGXhadZLWKR0XtnrWCaTubyWlj6sIO3nkVj6w4Ux153ovxTu4Y1j1rT5EYcb+eavaj8QNJvwhSQoV6gg1VWacTKnB3ALwfWmFaUNxQenSuBHQULsc1lTgbq2rkDGax7jHmVaKiQhc02WLIqwuKc6jHFaDZiTREP0q7asAoBFLMmTmn26grinckvxOQOBVTUGYqavQjAAxxVfUAChGKdyWeT/ERWmtNsfLV5ZMkgcJIOteo/EiVreHdF19K8u8557hCRzXrYZe6efW3ILqPYwzwRTjbO9uZlGVqaeJpZMAZIqzHJ5Nk8bjGa7raHI3qY0GfM4610FtlUU5rBhXMhI9a27QsQFIyKuKIZf8+KVAoGG7VUntSoJzWgLRQm8HmoL0HbxxQx3MN1wTk1bsDg4bpUBBefB5GeK0RCFIAGTSsFyK6Cyc/wANYl18rhVrav4sRYWsKbKkZ5NTPYqJPKkojVyeO1OSVmTDDIqwrK8C5/CpY7Y7dx71MNgnuZkEjC4GBgZrdu7XbDDOW5JHFZWUWQj+LNbDoTZq+7IyOKwqm1I9m0FQ+kW3clara/bFrVjjkVd8JYfRLYj0rQ1C2EkDAjqK8qpuetSehx2nsWTcv3lroLWUSRqf4vSsGzH2W+ZCMKT0rX2mNw69DWD1NkbOivt1BD7112sJvss98VxulMDdxsOtdxcjfaY68Vvh3yyJrK8TlLDJvVA9a6lgQorB0i1L6iWxwprpXTIHFdWIlzEYGPIZtwuc1UK81o3CcHFZchIkxXHex79N8yINRZvs521zkjFskmupkAaNgawP7Pdp24+XPFexga8Ix94+ezbDVKk1yEmkTfOEHStvPIFVLOxSH5hyRVwjpXFjZxnL3T1srpzpUrTEErxNujOGFbum60rgLccEd6wGODmoXzniuWE3E662HjVWp38N5AwG2QVIb23Tl5BgV58ruOjGn73IwXNbrEHC8u1O0uNctkBEZ3Gse81ia4yFO1axVI9akB4qJVXI3p4OECcvuOWOTTGftnio6ax496hs6lFJWLlhevZzhlPy966uz1KG6QMrgN6Vwv16Ugcr8yMQaunV5Tkr4NVdUej+YCPkI/OnqSerjFeeJqNzGvyyGhtWvChHmGt1iEcby9nonnwxjLSDj3qleeIrO2BKMGYdq8/e4nlPzynmkWPPLNmj219hrAJbnSXnimefKQDaPWseaaWZ90jFiarggcKKepO6pbbOqnQjDZAzBe1JvJHSkbk1GTg4FZM642sSk5GDW14Z1dtNn2Of3TVgbjTvvDFTGXK7mVakqkbM9htZ47qFZIXBBp8qK4/exq59wK8r03VrqwdRE52jtXQw+M3C4mTJFdirRa1PDq4GcXeJ2CwWyNlbaPPb5RVhWKLtVQq+gGK5D/hMkPIj5+tUbzxfcSArENuelU6kFsZLB1GdbrGqxafAxdwXxwtecXl095dPPIckniobm7lupd88hY+lRB+w6VzTqcx6WHwvs1dllaDxUaPxTi2RxUHSxfvsAO9b+m6YiorSc57VzoODkVs6VqRR1jlPynvXmZhGo4e4Qzo1wiAIMAUoPrTFYMAV5BpTwMmvkJU5zlZ7kD2YKuTVN38x+OlMuJt7bVPFA4XAr6vKcByLmkc1afRCsm5sCqhwJNtWnmEMLMetZ1pL9omLD1r6jk9w8p17VOUuas3l6MwzgmuOMQK+ma6jxJJttY4x1PaudAGAO9eHipe9Y613IQmB61Xu4PNUjPFXivFRMm3ntXIUYcts6rhV59c1UKGIFp5tuK1LgvPMEjPHc1U1TT7bZ++JLfWqQzkL/V1FwTbZlYe1VJ31i+jPymOM1vCOC2BFvCGJqhf3twqNkCNBW9Pclnnmq2piv0SU5cnmrWrWSJbxnaMY5NUdcuxLfh1bODUd5fz37RxRqQvevUpLQ5qmiMe+bL7VqusBYDI5NX72BbdirNuJpkcckvQYX1rrSORsXyQsGxRj1NVdhJwvSrcoyAq/iaglby0wKqwrixsqDplqfEzSyetVI5SzYPNbVhCufM7CtKcdTOchJ4mjQEjGelSqHniVACQafcDznUJ0rodOgtrdU3fO/pjpVVloFF6mJ9ha0MbSLjJ4rtYdJkktoZQ3DdK57XwzxLIoOAePavQvC6/a/DNvMo5A5qaDs9SsSrrQzb7Sl+x5Ubpcce9XdIjWDS/KdNzycEela6WYlKsz/uh93jpS2i28GoJaykFwc5rub0POSZh+LfD1/beHBchisXUL6VqfDvzL7wlcQzPuwvAJrY+JV553h2S3tZQYlUdq5X4W2t1cWN0bebgDkV5VR++elD4TgTGLbXpgBtIbpXfeE4RdXKlxuAIriNWhe38STJM2X3c16T8Nol+3DPINediNzuoPQ9Z0m3t57NRaqEdRXT6VEyxgSop+orNtdL2Kslvx3IHeugsDmMB+orOESpysVbyysp8rNbRnP+yK8p8b6HpsOoAQRbCeuK9plQcnrXmHiyMPqkgxnFZ142Q6Urseo5px6U1D60pIrmRsyCfpWRdrh615xxWVeDmtENEKdqlHSoU4qcdKopkUigjNRQrhqsMMio1GG5oZJdiHy1Vv+VIzVyE5FUr84Bx1oTuSzyb4h3EccoSUZWvOHmi+2h41/d+ld747Vbq/KscAV57fW/lXBC8oK9vDr3UebVfvE4uNkrso61JJFHNYySu2GFZ0T5G0CprhibQqO9dvQ5L6lC0x5uf4c/nXRWyjyQ5Xr0rn7KJmfp0rpbdiLRVYZbtVomRKjsoD447Cor1zJEGK49quWeVTMgyO1QX0omyEGFHWkxoz2hRFEgOcVJbnz3z2pYI/NjcdMUkEZj3EdKBheKMEnqK5+6YNJz1zXQTjzFO08iufuIisuW9aznsOO5qJbpJbqVPPpU0NtKykEcUiPFFaJtPPpU0V+mwgDk06ewVNzHuo9lwBjDZrpVgil03KtlxjiuduCGugzHPNdDHbq1g0sTdB0rmrbm9PY9b8Btv0KAdcCuimTcMYrjvhjcmTSkjbqK7lkyPevKqrU9Kk9DidatvLuBIvGKtWJE0IBrR1a28yNhjmsXT2Mc/lmuZnXFmhYZgvk3HAzXokfz2w9xXCCLeVYdc13NhzYRnPIFXCVmVbmGWNsIWY45NW2OBzTM46UyZuK150zalSsQ3DAA81jzn95kVPducnFUXJJqWz0qULEgJNOBBHpTYEMkgT1q3fWnkoHHU1mqnK7FSUW9SruweKXfxzUQOaU9Ktu5olpoIxpM0hPFAHekMOlOB55pvI5q7Y2LXQ3E4FZ1Kqp7kuVisDk8VIDhaluLVrdvVaiopVY1FdApJhuxUbNzTmqI9c1uVYmjikm4jXNJNA8P3xitjRynk5xVu4gW4QjHOK19ndXOZ1rSscrkGmkjt1ouh5czJ0waiJ96xkrHTFXVx+Tmpkaqu41IjelXCQpRuWl60/oeahjkywHrWzpOjXF/MueIe5rqi0zlq+5qR2OnS3+TEuEXq1Z1xH5crKTkqa77V5rbRtJNvBgORgYrz93Mjsx6k1lVsiMNNz1Y2l+lFFYHUxytjqKlypHIqCpF6YpoznZK7DqcAYFNbgY71ags5rniNCQahubd7aTbLw1aOLOaNem3a5X8wngUoJBGKGUA8UAHNQbMlEhxzThIAOTUVB6VRDRMkm48GrUSk4PeqMA5rTtwcZxT5ebRmM3Y19LvXiG2X7vrVu4ujM2I+nrWXGPkq5AprjeX0+fnsc8p6E6KRzVgDJHpTF+7gU9TxXpQioqyOOTKeqZ+zEDvVfRYSBmrd6N64HIo0xCAeK6HO0LHB7K9TmM7xA+64VV7VkmOQjIrQ1Ylrw1XVsDjrXz9d3kegloVAs2eDzVO7WTdsDZY1oXE5VeD85ptnb7cyzEbj61CjcCmkAtotzjmsK/EtzKS5wg6VravqdtDlWfdjsOa5S+utS1JjHYQlYz/HWiiBDqmqW2nxn5gZfSuXZL/XpThWSCult/C2ZFkv3Mj9cVvx2sdvBsiQKtUnZ6A0eKeItN/s66RG6E9atZjhtFMQHmEda1/ilbiOOKRR3rCjU/wBmxSAZYjivVw/vI467sYVxEzXW6U8k1oTyAWwSMYX1qlqm9Jhv4Y9vSnQh5YwGOVFdsI3OOTIpZMDgc0qxCRMtwTT5FVGy3NNnbdjyjwK25TPmKEsJjf5Tx2963NPQ+SuFrMKMwHHFb+msvlIh59q0hGxlJ3LNhZm5ulAH0rpo9LEVxGudx/irJ0sz/adlsOfXHSup09HEUpJ3XK9qmerLg7K4/UtNjksJYwo+7waZ4Ev1i0e7tZOGi6DNNhmuZklSXIOPSuZ0mZ7LWpecAnlfWlKNgjLmWp3FjrztFKhGR246VzzXVxJqRk3Esx4Nacl1aJpzCMDzn61j2N1BGGac4IPBreLujCUbM7LUNLkufCE5MuJiM5PasD4WW2pxzXTWshCL973qafVri80yWOAkwqO1Y3gfXL+y1RrWxyzTnBGK4Kq947KfwmR4mkl/4SWdpv8AWbua9I+HDgTIfXFcJ8QNMvNP1YTXinfKc5rt/hquRGx9q87Eqx3YfY+idFYvAvpitQRYbcBWboybbWM+oraRcrSp7CqbkMoOwn2rzXXB5moynvmvS7r5YHPfFebX/wA93I3qa58QXSIB0paOhpRXLE6GRTdKy7ofNmtWcZXFZlyMNzWqBFM43AjrUqnNMI5p6DimWOpuORTsGgDmkyS1EPk4qlfD5XI64q9CeMVUvASj/Q0oPUiR4d42WSXUpTF95T0rlLRWuLiQyjJ9K6zxbL5epTP2zzXIfbC165UYWvfo/AjzJ/EyW104AOzcegqS0tY97l/uiq6XMrgqc47Uy5uTHGzMetdq2OZvUnskhM8i4GO1asEX2T535XtXMac7GTKnnPFdQ++S3XzDzjgVS2JYxJDvaR+E9Kimi3RM69+1KqtLgMcKKfLmOAjqnrSaAp6e/mSlD07VLLGEJXopqLTlUuzjtTZ5G+bNKwCSzLGpCD5qwrpi8oJPetdGXYSTk1kzfvLkBOTmpqLQuG5elts26Mh59KiihOOhzWsirFHGjdSKsW6Rq+4gEnoaVLYKi1ObjjIu13jj3rpnLHT/AC7ZeGHNZuuBPtSLGATWzpDmG2ZXXJxXNV3N6ex1/wALZfLi8tuD3r1ED5RXkXga6X7ZgcHNetW7b41PevMrL3j0aWxSvUzniubu4fJuQ4rrbtflyawdQi3LnFckjpiS2b7gvNdxpnzWSgV5zZSMpA9K77RJCbIetKLN4bk7vh8UyY5WnTjBzUMj5GKyoqXO7ndTRm3Gck9qiETseFNWJCA/PTNbMHl+UuFBq8TV9mbym4mRpUR3EkYIrRuU82BgeSKm2qmdoxmkxkEeteVLEtyuZe0uzmjwxHejJ79KlvoXjnY7flqsrEmvVpVOaJ1xd0PPSnL0puCaUGt4lDh1Fb9jjyV8s1z/ABU9vcvD908Vw4yjKotDOSubd+gaBi5rCHWpri+eVdhquDijB0pU1ZhBBIcGoWOOtPbk0x+a9BGljc0TLQ1qOwhjZiQMCuXtL17dcLTLu9lmBG/g1sqlkc7oXlcrXkm+5cjpmq5bHJob5e+c1G/Nc8ndnbGOliQNn6VMh4quvAqeMO33Vqoxb2M51Iw3Y7+LOMVpWms3lqpSGTaprJJIJB6ilBqlJxMnCNRXNC6vZbpt80hY1CWHaqwbigtjrSbcioQUVoWQ1OzVZW4qVW4oBomAzWjoSI15tlGQe1Zgcd6lglMU6OOOaum9dTjxcW6b5TtAyxBhEgC+tZ2rWf2tBIv+sFWVu4hbq7sAMdKx7zVmLFYvwNehKUOU+SoUK/tbmU6MjbWHSkAOaWRi77mPNOArge59XTuopMTFKqFu3FOA3HFWIIy7qi9TVRQSlbUWCHGOKvQr2q7Jo80UAkAyKhiXbwetaWOaU0yWJPWrcUe3oetRxLxzVqIfnTOach44GKRKV+oFCjiqRyzZDIOTUtmNqMT6Uxwc08Arbv24om/dIjucvfTA3T896pT3sUKkyN+VWZNP82d2kkwCaY1haq4Cpvb6140tZHRcwZby7uJs2cBYdmPFPFnqNzxdXRRe6AV1KwYjwoCr6YqAwbWJNUlYDGt9HtoPmMe9vUmllYR/LGoUegrUnIXpWLdt+8NKTGiAtvmPNSSR5Q8VDCpM2RWkIS0fIpxjcUnY8n+KSZs146GuaTdHo8DAdBXefFKzC6U0mOlcTDufRINg+tevhV7pw13qc7qCyXEvmMD9KvWsQ+znA+YCrmrTW/2JFTHmd6r6cpkiyo471209zjqaIwr0sXOauaDCZ5CvVanvrPdlxwewpNGl+yzlscmuhI52ya6g8mQxkYHar2nlFfkfN2qvu+03atJ3PNatrZD7UpzkemK0SIbOm8DQNdauQi7hjn8quX8Fzo2ryzEEYPPvW58NLeMXchKBWrW8Z2kcy5Venf1qUveG5aHJjUorxJRtCyMK8/1XzLXUJJFPJNdaYtlw5XoOgrmNaEk0z8celaTjoTCeptLeWcvhuRt2brHFcibmViSSevFbngbQ5dYvJYWYrGo5rPv7KS01Wa2KH5T09a54ys7G7XU6/wAHXkEVhLFckFXHNZug6naaT4oN2uHRCSKytOSSS8EC5QMDj2pmn2gXX1jul+UHnmpnTu7lRnZHX/EbX18R2cNyIvLVenvW78MW3QJjtiuE8YSrEv2aDiMfdFdp8KyTZx+teZjo8qPRwbufR2iSb7OPHYV0MQ+TmuT8MSFrdRXXRj5a56Dugq7lHVDts5T7V53LzIx967/xA2ywkA9K4HGc/WsK71NKRXbtik3YNM3GnBSRxXMjdivjHNZt4MngVouOKoXXWtUCKLU5DzTW60qdaCyYDJp2ymjjFPzSZDJohgYxVbVCFgc+1Wo+ap6yP9DlJ6AGimveIkeE+K4GvLyURHvXM29iFu5AzZ2jmt7XL2SO7l8rox5PpWbA0O6SRnwxHNfQU9Io82erY2zgR7Q54qnqdn9otswfeFC3YClY+nerFjMFDrIcBu9dq2OLqZenxNH1610QlZoU3fe7VkRhGuWC/dB4PrWxcSqbcBD89UkDZWYSscg/hUsziS3KfxGmRtIq8dTTgAq7j1ptBcrW6iBXLflVdpBIxUd6kuGO0kc+9JZW29iSeaVh3Ip4AFLA49qyDuimDAZwa3r9XIKr09awplbfjrWdTYqF7mo2oRyhC/3hVsTKyhgeBWPPbOsSsykZ6U5SxTGdoFFO3KFS9yxe7Xu42/rXR6PKtxDIuOccmuNZyZUA5OetdpoUSxxtk5YiuWrudNPYn8LMYdS44w1e0aY++FCOcivFtLzHcM/Q7q9f8OSiS1Q57V5tfc76T0NS6GYyKx7hMjFbsq5HFZdxHg81xyOqLMHaVkOPWu08PSA2gx2rlJo/nyBXQ+HmIgYUo7m0Wbcrbhx0qo5FKJRkjNMlbIrdRtqdtKaZVlGTVmwucHy2NV5OhqCEM1wuK5cVDmidUldG+DkU4c02NcLj0p6g5r5+SszlaEMauuHUfWs++0oCMyxGtXAOAxwKytV1NcGGE5z1NehhXJm1PmvoZI460nfNIGzmkzzXqpnbeyH55paUwSFN23j1pFPGBTaMYzUnoJnmnAkjPamZw1aGk6fJqVwI4/u9z6URjcqclBXZQZhTN2eldhceGIIIGeSUAgVyM6hJmVTlQeKtxsFKuqj0Ij7U09Kc3SmE1NzoIpKRI2c4UZpScHIrVtBGYwYxz3rqwtBVpWZ5+YY14WF0QW+n8Zkb8K0I0SNMKtIrZJp3Svep4OEFY+GxGaVa0r3Mi/iaOYsB8tVt1bd5H50JwORWDghyp6ivGxtD2crn1uT4v21Oz3JQ1LkEe1MxRXEeySLzxUg471Gp5p+aYmPBOKfuzios0BqDJq5MJHxgk4qSP1qupJPNTKwA61fMzL2UY6okwc8VKBgVAH5qQNmhMlxJF68V0PhOzSe63Pzt7Vzq9a2vD159mvFLHCt1ranuc1bRHdXBUREcbcdK5J0zcNgcZre1C7QwfK2QRWVBFuOa3klY85O24kY46VOo5qQxALxTOhrMhyuJIeaTk9KRxuqxDGWTIHNaQRjOREF496JzttGJqV1wtQ3/ABa471nXdoscGjAEZZmLHipEiVDwPxpyo3PFOVCGGa8TeRvfQY+VGc1WlYscVPd9lHWowoUc9a2EULlDtrGnTLmtu8kGCKyD8z8UhofYwAnmtuG3G3iqllFnnFbMCAgAda2ijKTPL/jGnleHpMV5ZpEufD5YdRXqvxzG3w84BwTXlXhBBLpDpJ09a9LDbHFWepXn0yWWxa63celV9GvvIlKOMoavXz3BV44STDWfZW6kksOa76Ubs5KstDWIiuZS7fKtU7uKGFl2VM8o2JEOPU1Tv9hkXyjuA71vsc97o0EjBlicLxXXQ6esa+crhjgZHpXPafGoiUMNwHQ1tWpdR5YY/N0rRIiTOs0PfZW5vIX471qatqAnjjD8Ais7Qo/KsvJm5ZiKu+JrVRHHtG0jrVW1Jb0OZgtXfVEG0mNs1neILRLWecIu4ntXcaRLDAcvhn7HHWsjxla29xKXjYGVuwqmrkI4zw5eXumedcWeQD1OOlUU1dhqT3lym9yeSa3dOaU28ljDHvZ+4FMg8L3V/OYSmCveuRR987L+6aGnyWOtXkTWsQRgOaparpjJqjFIjvyORXT6T4Ul0q3kncbhjt2qDQL0z6jLHImWzgAirnKxMFcNX8Kwv4Ul1SficAbR6U34YOUt9vvXa67ageCZ4SMnGR7VxHgBTG20eteJmTdj1cEmj3/wjJlFGa7mP7orz3wkcBRXoER+QH2rmwr90qutTH8Tti0bFcQBxxXXeKpCIQoPWubSFgg3daxr7mlJaGOvHWnh8cVGpyadgk1ijUczcc1RuR1q29Vbn7prRDRnN96nR9aY/WlVqdiiz6UGmhulOxSYmWIgcdKzvEUnl6TcN7Vpwfdz3rB8ZkjRJ1BxmrpL30ZT2PFbpo2SVzgsSa5uC1mljuZQCUWuk1Sye3tw+dynOah0+aBNJmXI3ntXvLRI817s5i2t25J/KkuCynCg1u28C7MkZz2ptrHax3T/AGsgL2rrT0OS2pQ0dMyHeM1oSRYkBz8veoFKGaQ2vK54NWIZN7YPX+VUgkidJk8skj5uwqvdo5g3KePSklTEgC8j+dW5XWG3x3PamIoaeiujCQdaaqtDNhBgZpy7mxt6nvVx4xDGd5BPakMtMLdLMvLjee1clqx/eqQMc1vJbyTKXJ+XsK5+/YfaAuOQeazqbF09zXjvY5LJUdctjgUxrGNoS7Hax6VbtI7R41zgGmahD5uPLb5R3op7BV3Mi5tY4biIBst3rrNDtt2WLZ46VzFzDi5iUHJ7mur0SGUK4zkgcVy1dzpp7E1uinzNvY16L4Ml3Wag9a840lCzz7uoNd14NlwChPNcFZHbTO7Ublqjex4GavwHK1FdJlMVxSOmJgyqD0rS0Q4jYVTlXDmrOmnYxHrUR3N46k0xZGbHWpreXzFwTSXCg81WtXxNtHeu3dChJxqFl+RxTtPXNyuaSYEHimJKYZAw6iuSsrqyPbSvE6FQKdtxWS2psU+Veatafd+cMPw3pXh1sLNanM4tD9SJWyZkODXLY7nk+tdbqag2L+lckx+YjtXZglaOp1YeOguaVT+8FNpD0r0FubVY+67HQpGJbTCjtWIQVlKntWxpUm+LFVNTg2uWWuqULxuj57DVnCs4yKJHzDPStPSNVbTdxjXLGsw8j6U09KwvZnuuCqKzNG/1q6vAwZiAe1ZmfU5PeikznpRJt6mlKlGGwjHn2phPNPINR45qTYZwTzVnTpSJNmeKrGiMlHDCujC1fZzOHMcMq9Jo3ipB46GjDHtUf2hFiXeeapz35AKxjivoJYyEY3PhKeU1p1GraGj5iIPnNYt0Ve4Yp0qJpHdvmJ5oUYYYrx8Vivas+ty3L/qq1HqvPtUmwU1RTs45NcJ67EZQKkjgkdC6KSg6mi3ia4nWNe5rtrSzSC08kKMEc1vTpcx5eMxyotI4Ycg4oA5qxqds1reOo+6TUaHgVEo2Z0UaqqRTQzoaXNOOTyBxSD36VJqwVuamVqYAO1PRDnpxTM2TR/M2O1aVoOwqhCuOa3NKty7gkcVvS3OOs9DQtEZlHmHIrQjCqMCmBQoAFPUZFdD2PLm9RGJ3e1MYHNPJx8tLsPccVjKoo6EpMZFG0jYA49avgBFCr1qOFwq7QOtSdFz3rohtc5ql72K8oOABVa+wVUGr3UDNZupH95tBrkxTsiqaK4jXqKjmAVSRT1yByahuSdpFeakdEWVcF3yaZcfKvFTL8oyap3kvarLMy8c5IFVbdC0gqW4YE5qSyQFs561KBmraxYArUt0wBVe1TKgYrSt0HeuiJjJnj3x5b/iVBO5rzPwdEsulunRvWvRfj02/ZEvUdq838FF45nj9e1d1B2RyVkaLR/YfMichg471zdsp+1Op4BNddqGlXN4zyBsAdM1y9vbyxXxRlJHpXo4eWpxVloXXijZGeT5cdKpNagxPLEcgdRV+5tJntvukehpJ9PurGwWSYEK/b1rpkYRWhr+EtO+2yjdxGPu13A0KNJAQMyDqay/A1ui6cJAOvSuxgWSSEo/36tEPcp2NpI7hiu5U71LqqG6XAOSB0rbsoUeweOHiRutZRV4TtcfMv8XpTvqJrQ5aOaWGdXdSwTIUVSvC0jM27/Wfd9q6i5ijuY5FAAPY+tcnJYXbXO1lJXPB9K0voZ2ZveBoBBflJkBY9GNXfEE9xpWqbYlCp/C3rTLHTpLJ7W537hnkVa8Z/wCm6pDDbRkjHK+vFcSf7w7uW8DS8O6k90+y5YNEOuRTNa0qxsryO6s8eZIfmA71hhLm2ZVhyufbpVywlfBk1EkHoue9XUVxU0dfqFtHN4ekCD7yfnXmPgwhL6RB1DcfnXq9vE3/AAjsgxkbTivJPC7bdYnX0evFzFaHqYTQ9x8NSbWX0Neg275iX1rznwx8xSvQ7UfuxXFhth1tzL8RRCVoucYrJuIGJG09K1/EjbY1YGuYN2wPBzWVd6l0r2MZRignFIDim5yahGo7J/Gq07ZXFWC3GKgkXPSrQ0ZkwwaQDOKfcjDe9IlWMf2FPU5FMp8Yz0qGBZhzjBrn/G7bdHk9a6BK5jx6x/szH97tWmHV5mVTY8t8RXO3Tip4Jrlba2lW2a5Z/kPaug8TofI2qPmA4rk7V7ud/JOSnpXvdEeY3qW4bxgc9qqzuZ7pdzYVu9TyWckZJI5psESeZ+8bBHeumOxzvcvWEYtJwr8oe9T30Ww7oRwfSqoYgjfznoatveCJNvVKtCZDHlnwDkVofZt0AabgDrVS0ZHfjj+taOpZaBYk6nrTEVtPSNpmcD5F71S1EPJI7Rk7AatzobWy2r949ag08l3YMcikAiyTxWb5PGOBXMSHdcBm7nrXXakd8LJnFczdwAYZe1RV2Lp7l+6Ty7dGjb5qBJILbbyWboagXftjDHitic28MUTZDPRD4Qn8RmmJop4fPbLN1rrtDukUsgGciuXuIXur9D0U11ekW6IWH3mA61xVPiOunsSaIRLcXGB3rqfDZ8q9K1zPh5dtxOMYJNdHp58vUFI7muOqdsNj0a1HyCnzp8tRae26JatMMqQRXHNWN0zDuI/mOKfYr+8FWbmM5OBTLNcSVj1Oig7ySJrhCV4FZsSlbkEda25F4qlJGA27vXTGeh6E8JdqSFc/KKrvU8hGznrUBwRUdTtjFpWFjODzU6MYyGBxVYdanb7ta8ilGzMJ7k97ftJbmOsZTyauTcrxVLoea5VTUNjqorQdS4zxTQaXOKpG72NPR2PmFfStS9hEsJOORWDpkmy5BPANbt1Oog4PavQoaxsz5nF0HGupROfkXa5FNIpX5c0qxkms50He57NOdoal3R9PW+kYMcAd6deaLPCzGIblFa/h+3McBYjBNbIwevSmqSscU8XKM9Dz2RGjBDKRUHXpXoNzZW1yCGQD3rj9atktLkpGawqUuQ7sNiva6GYynqaYwOOKfknikIrE7rDSWP3s0mTSkUAE9Krmb3M/ZxWqEpwz1FSrEccikI29qCWEO+RwIxk1oRaVdS4Ow03Q50guwZAMGuzikDxhowMV1UaakeJj8bOg/dMvRNIa1cyzfe9PStoAGTOcUJkkk9DTsAV6EKaij5TE4mVaV2Z+r6XHf/MDhu3vWS/hycqfLOfaunxz7VFqF+thbsxODjisqtNJXOzA4uqmoo4W5gaCYxvwRUWCelWppWupmkfvTVUZGBXnSWuh9bBtxVxiggc1MnIo2U5QSQF60krg3YsWyFjjGa6XTl8tRxiq+kaeBGHcc+lbKRAAYFdtOFkeZXqpuwi81J91eaULiiRd3FXUdlc5NxLdPMfOOKtMo6U2Fdie9SDk818dmONl7W0DohDQh8rDAintwtKwOcCopWwOa+gy2tKdP3jkrRSegvbNZFzlpie1a0jBICWOKx3brmrxcjOMSN3A4qJzmhycmmda4VI1iQSkgHFZlw5Oc9a05RVGVAc1dyzJkBJq/p6ZcYqJ4/mq/pcfzihBLY3rSEbAe9XYk5qODhRVheAT7Vunoc+7PBPjMfO1rZ2FcT4VKQ60iuPlJ5rtviPEbnXJnPY1yWiW6DxBEp45rejIirE7LVdIuL6VTaDag61y+sxPY34jIDP0au7uzdr8trnbjrXC6tMw1cmbll+9mvTw2rOCvoiaylhtrbbcY+c8Z7VN41OdEgVWEidiO1YmqQ3F1Gr2yEp2xTXtNSGjFbmN9i+tdrRyKWh03w9uvs6gyHKdlr0Nnby1cLy/UVwXg6wjjgS5nbYB2r0KJzdqm5MAVp0Mr6klrG0CNNH97uKzbu8DtKki5Y1oI8scpjxyay78CYukfyyDofWhA2QB4LZGlDhmHas241+3FtL8uJu3FRrbStemJ0b5zTPEFhDZYEi5yOfeqsLUxdO1zUVuYZJSWtkb5h+NdnqXiCxl1S3kgIJI+Y/hXnd7dtDG0ESny5O+KsW2j6h/Z6Xcal1HIFYyioyudVOXNGx6YL2C6Ak2ghawvE920qwugwqnnHauf0u/kC+QxwWOCc1q6hc20CLFcj9yf4vWtKkbRuFJ3lY9S0BxL4aUBfvIcHPXivItHHleI7lR2evSfCN9HcaOUt8hEU7a8ysJD/wl90rHndXg4/WJ69HRntPhR8uoNelWwJjWvMPCh2uma9OszmNa8/DsdZamT4rGIVx1rjm68V2Pi0EwIR2rjJjyMVniNy6OxT9KVAAeaaOtO2k1KKFIB6VHIuKftINJIMitENGXedeBUEZq1drzVEEhqbKLaj1pYwd1Ih4FOj+9zUsTJ+VGa4/x3cxfZo0ZsMTXYvyo71538RkBkh+tdWEjeZz1pWR574ylWK8hMTZHes6K+t1GUA568VL4rhxcxYPynrVELbRgsSOnSva5TznM0PtMMkD4YFscVznzG7KnuavWUDSzFkOY6haMrdO2MCt49jLdl1JlVlVxg1LePE2wKM+orOjR3fceR2rQWPBXcOasGaNlGbbEsiZQ9Kdd3BYhlHDdKHviVWLpjrT7gwyKGPUdKZmV7wh7Itu+c9KpWy+SDvbrV+8i3W4cHhazoGBY7zQBoIkbW7TSHr0rndUuEaVIYfmXNa96u63VUb5a5wbVugxGQDWVTY1pbmw1pJ5ChRjP3RQLN49olUn8aW21RmlVHHy9varrXcNw+G6DvVwXukVPiM+6uXFyscPGOldf4dhd93mn5sVxstxFBf70Xcc8V3mgu8lk87jkiuCp8R209hukjbdS445rdQ7ZkYetYWkgl3YjkmtvoFI61yVNztjseh6M+62TntWmeaw/Dsm61XnpW4vauSaLTILhO4qrCu2UZrRYZFV3jw+RWNjqov3kPk6VTm6GrrfdqnMOKo+kpaxKkgODVN5GVutXyKoTjDGlc6opPcb9qKtzVpL+PgE81mSDvVduarnaG8NGWpuSTI4yDVVjluKzVYqetPEhHQ1LlcFQ5di+OtGe1VFnIHNWIm3AGhCdNly2GOe9TSSMRg9KigBxT2IzXXSnY4qtDmdxhXp61LbjdIBjjNRE88VZ0140uVMpwK7PaRaOadKSR19mipbIF44qTNQQ3cDIArCpRIjdGBqOZHlTpz5theik1wmtymXUXPUV3F5IIrSR8jgV5/M4eZmzkk1zV3dHoZfSad2QkED3pufWpH61Ga5D2kgp8PDc1FnmnLyaBSRfDKQKaVXORVZSenapkftVo55QYjRjrWxod9IsywnlT0rKz2xxWhoKb7xTt6VvRk0zzcxoxlSdzrwp4NOHWncbag8+LcF3jNeopHxMqMm9EWUXJrktfkkkvDE4+UdK66IcbgRiuR1451JsdK58Q7o9XKqbU9UUETHAHFTBMUi8cDpUo6V57PqHohhAxU2nxB7tARxmomx0qxYMqXKliAK0pqzMqt3E7GLaqADgVIPXtVGK8txglwBSyanbKv8ArFxXapKx5Dpyb2LoYZ60pPftWJJr9mpI3g1Wl8U24yIxmpnNNWLjh5tnUJIDgZp29R1YfnXBX3iWeT/j3XaKzpNSv5xzKQDXz1XLVOpznbCi7anodzqdtb8vKM+lYV34lh34hXc1ceVdyfNctn3qZEVRx1r06MPZqyD6tF6s3LPVrrUdQCMdsf8AdrZkXBB9K53QkK3JkA6VuF23c1hXd2cdaMYuyEkOeMVGQRzUxYFfemHniuYwK8pz061SuF4461osox71SmHXHWi5SKSxktzWlp8JBGKht0LN0rXs4sYyKuLFIuw52gVM3EbH2NIiHsOaLkFLZ2IwMGtuhj1PEvFqiTU5zjnNcn4dgW58ZQQOcAmuq18+bqcuPWuKsJHtfGsLIdr7uK2w2rM6zPab+1fTxtjGVx1xXl+oWH9o6vcN0YV6dcXF8ZP9OQmNlGD+Fef3m5NYunjU4r3MMrM8yu20LpzxWVgsU4GSeD+NbfiPVbd/DEi20avKwA6YrC0+xa+iKRnDA9ak13Tp7bR3KAkpg8V2SSZyIPDNlObaITN8jcgeldrHK0VoueSvU151o+r3N2EQHGzoK7jT75rsIkp4bgjHSqtoZN6mv9qAVJSvTrWZrLbgLu1GFX9a0jD/AKKN/wAwHQ+tUHXCujf6vFJDuVtL122lv4zcKBjhaPFktvdXkSuQh/vVhWVt5urFWTCg8e1J4qDJcHaeFHBq+TUXPoT+IYLKLT3cKoUAYbPWs7wt4ttms5LK4IVEB2nHWudmS7unFvJI21uxqbQtItrW/aGf94/5VlWjZo3w8tGV2v4Z9SZo8iPdx710M0Ul/p6vKPLRehNOk8P2aT4iwHbkLVnW40h0WSFso3HIqp/AKnO1Q7/wJDdx6YqQKptmXG8Yrzq7iNr8QLhG7sK6/wCGK3kFrAIroyQSZyhHSue8bRfZ/iOMfxEc/hXh4qN4M9qlL3j0/wAMt88Zr06wb90teT+GXO6PJr1LTTmJea8ujozasUvFjf6OtcPM3Ndp4uBFsPWuEnY7uKzxG5VLYF4FPyRzUWeKeCcUIB4OeKjlXC804HPHSo554h958GnzxW7NIpsqXAOPrWc/D1oysjglTmsu4YBjzT509imrFmJuOalVuaowyg8ZqwG4ouZsuhwF9a4TxtAbq6jCdRXWvKQPauW1ucC9Bdc5rrwnxHNW2PKfFsT29+izDJFYN/C87B4gdorrvGDW9xqkfmNsUdT61nalbqsKLY4Knr717cdzzakXa6MzTLgwRMjjLHvT/lEBc9WNWltxBBmRcv6VmahvIVkGAD0rWxjFmpEi+Wgx8rdDVmSLEJbqR3qlaK0qrtPI7VowzYYrIPl71aG2VkKSkjdwO1MEjswBHCnirckcS/ND0PWq0U/m3IDDCmmImvWJiCgY9qpPIirsXlu9XtQdXJjj4PrWbDEA5eU/KOooAluNzwkBeg5rnEdkussOCa6q4liMDBecisVUjWKRmH0rGozWEeo64mi8sMi4aoYQZeUODUsTweTiUYPar2mRW7o5BGa2j8JlJ+8ZkePtSqwywNem6A5urGTaMKF6V53A8Eeo5fpmvT9A8ldGlkQgqR1rz6nxHdSehS0uPaDgcZrY2/J71m6Thk3Dpk1sFcpXFN6noQ+E6HwxKfL2106Hgetcd4cfa+M118PIBrmmBPkU1hk0d6Wsjak9UNYfKapz1eI4qlcKc0j6fDu8UVgpJqpLHlj6VdH3sGobiFkQvjikdUWZUy4OKrstW5SCCaqSOMUzrjsRsBSIecUhOaYpwc1JViUkdCat256bTms9iauWR5GaaJktDVhJ280rHmpI1+UU11xWqObci9aNwHekZuKiJOaOZj5EyVpHU5VjQL2dPuyGoMmmsafOxOjB9CefUriSMo0hKnrVBnI6dae1QOcVEm2XClGOwrzsDUZuWHXpUUku3qKrtcqeM1Jpyo0FlZugpfNKnOKr29wpIGasTsFTIFCJcRfteOop0d2GPArOkfdkioFlKN1qiHA6FbjKYA5q1ZXstu4MQ59a52O+2D3qeLVMEcYq1KxhVw8ZqzOkudbu9pwSKyZL24eTcXOaga/EgxURkDHNaKrI544Cklsa0Wt3saFBKdtV5b2WWbezZJrOZ8mhWOaTqNjjg6cHeKNX7VJjrTTeOB1xVMSe9MdiTU3NPZotPdyEcNTBcy5+8arinDrVJg6cSd7mY/xnFRGSRgAXP50lJVcxk6UexLH1ySalBFQx88VIEINO9yXFImHtThIQMAU5U+XNMcAUGfKNJYnmpodxNVSxzV62GVzSJmrI39CTEbMa1CBVTSYyLYHHWr201x1Nzxaz94j2g8CkK4+tS4xzUchrJmKIX4FUpeSfSrUrcc1VIy3SobKLNpGDyK27OAuQAKzLNNxCr1Ndro1iqRhmHNaU4uTM5yshlpp4VAWGaq+ILYR6dJgdq6YJjAxWP4pXbpsnriuyUOWJzqV2fP8AqFkTfu/qa871mJ7bxdE68HcK9i1GAYd8d68x8UxKviW0fGFZutGDfvDr/Ce22OoQ3+kRJcIPlQdq8y11Wi16fYhMZ6jHFelMEi0CEBANyglhXn/iXxFavMLSJBxw7V71Lc82rqiroDlLhgF+WtdZtlvcq0e/eMHPaqfhY2zh0Vgz9jXU6WLd3milRSSOeetdMzkiefaLoMiO9yxwpPyrXaaVZolu3mf66sJdQWXVprQMFhjPy4roIDvkHlnd2zVp3Rk9yxFK80EkXTH3arWVvIBN5nJ7g1JdRtAB5fDjlvektNQeSB45O/b1oSGzGs4zHqkgUbc9+tZl9bS/aXaYnaTwxrXhvIbWeTzOpqKW8juYl3MMnOT61tExmcpeOwvlZU+cUml3ET6m/wBoUmR+47VuSotvNulQOT0PpU/hy2s/NuHGJSO/pXPipao6sJFuLJLRIH/el87eFard/bQwaLLJeYlX16Uw6fHJJi2k2qD93HWk8SWgbRX3S7WTGR1olK8DOKaqGn8O7ie3WNDAfsrn5R6VjfEmMJ4/tZAMBu34VueGb3UHsrSO3i+VeN2KzPifG6+KNLeXlznJ/CvHrq8Ge1RfvI6vQjt8s16losga3THWvJ9Hb5I69N8PPmFK8inpI66moeLmHkAd64GdsNzXceLW+Rc1wt196ssRuVS2HAc809/kjLDqKheXZjd0qcJ5sB2jOazlLSyNIx6soSXJdSScYqm8c9w3CHFXLOwZZC0h4z0rVVAAAF4rmhhp1Hds6PaRitDlp0uLUbmBAqg9wZCSK7G6i3oQRxXNajaCEMyd+1byoOmtGCmp7lC3nJl21qpynNcys2y5weua37WTeg7iijO+jMqsbCSsVzXK+I3n2l4V3H+VdZdKChriPEc9zFKVi+7Xq4T4jz6/wnnPidZPtEbSH5yeRUc8s1pDGDxVq+L3mrRLJzk8g0eK1iiWJEOSB2r2Iv3jil8A0aijwHfgvis2ecMoBGUPU1Sw5AAyB2qcxfulLH5v5V0s5YmlpjSLMWQfL6VZExnuGBXGe1JYT/ZWUKMhu9S3BK3SuACG9KtA3qOiZUVwfunoKqxkIWYLyadfq6AHqD2p9rF5sZONq9qAuEZWHDvznt6VDK6yIMH5c/ep93F3jORVa2+ZthOFzxQI0riSyi0x0Qb5sdaw9Is5L2VlY/u81f1a3aKLahyMc1Q0m++y+YEXk+9Yz3Omnsbw0GGSLaCCR0asm+02WwjLRMSO9WrTVJghzkrVi4vReWrCTpitrrlMXHU5qyKyTfvRkk16Toyk6W0RJWPFcl4ftrWS9AlYYB4Fd+7Qx2MiKVPHGK4KmrOumtBmkRhIAEORmtgKSmKyNFBFuv1rcQZT6151V+8elS+Ek0h/LuADXaWbZUVwlsSt0CPWuz09y0a1hMGaVApF6Uo61kzSDsx20kVVmU5NXR0qvKpznHFI+lwjvBGbICDzTLm4byNnapbgc1TuPu0HfGJRc5GKqyLxVmSq7mg7IrQhIwKZUjn5ajAPakUAGTitCwTJHpWeud3StvTYxtzTRnUdkX0XjimSDPSp9uFqFgaq5yorOhzmomWrTD1qNloNEysRTGGTVgrTCOaQ7kBXAqtItXWFV5R14oKizIvTjjvVID1q5dgmSq+KRqEbbHBq410ZF2kcVQIOacCRQFkT7hSEDrTAcik3c+9MTQpUZoC80oIpw9apMhoenFTp9ahX6VMPpVGbRKgzTwOajQgdqkB5oIY4daMZPFFAOOaCWGMUCkJoB5qiWOPFJmlpQOaZDHRE5FXFjYAEiorePLjitKbAjAxiqRlIr7sCqlxKTwKsydKpSLyKCLD4QGIJrUgXhQOlZ9umSAK2LeLLIByalnPXdonT2Me2zX6VMBmlhTbCqkdqeF9K5Zas8Ko7yI2Xiq0lXHGFqlN1rNkplWao1UkjAqaQfL71d0qzaV9xHy1FrlNl7QbQOQzjkV21ooVQBWRawBAoQdK2YBhRXdRhY5aktSbOeKw/GHGmvW4vWsLxiQdPIrWt8JENzyrU4SLR2AryzxlaTNf2M6jgv/WvZtUjUacxIzXlHjaaVRatEPlRuvpzXPgn75rXXunqssLQ+FrTzP8AWbRzXk/jqwjivzJa/OzDkCvWtOmbU/CFs7fOcda4/XdKA1y3eRNsZznJ9q+ip7nlzWh5poMtzDe5Qtgdq6Szv9Qa7mFsjs7DGPwrThtLOHW3jiVfmxk12/h+2tobyQmNCSPlPrXRORzxhqeWeF9LnXU7h7timDyp96762ZLGFUY8j+KsbxBC0fiiaKFdqORgjvWzbwlZB57buOpHSri7oxmrSKjalI8zMwx7YpkM5uLopGvL/wANaL26u5KrwapK0NtMs0T7iDzxWiZn1M+SyE9w8Up2SL933qhDp8kc7AnlPun1ra1KVJLxHgH4U+4QRoZEx83Va0RMmcjqNzNJqUcb5C9CPSnSyPpN8PIO2BuWPXNX9WaJbRgpBlP8VZcemX4MUtyDJA3QGuTEq7R14SXus1F8R28riVvlReNtXbjU7IaHJJO+6I/pVJ/DcNw+5JQrNjC4qfUvCcTaY+JioGO1aTS9mYwbdQ3vBuq3DwQGxQMmai+KvnPrulSXC7WOeKh8NWt1o8Vr9lO8E81c+KM0txdaQ0owwzmvIrfAz2KekkaWkfcTHoK9J8Nt+5WvMtIbCR59K9H8MtmMYrxI/Ed09h3i4/u1riLsncK7bxdxACa4a4JLcVnX3HTC8iM0I2dasxyLa2Y8w7QOpplswVMMaz9SnMpWJBkZ5rhlXjF3OlRZsW0izKHXoelTnpUNmuyFFHTFTgZr0aM/duYtakTANwaydUtw6Eg8itC8LhSUGCKzgs0hZpeh7VMp82hSVtTh9YAgkJ6NmtPSJS1uCelUfFEXzsapaDqIKGLoR2rkS5ZG7XNE6p3yprjtblb7YVVMk10qzrnk1g65s83enJr1cFK8jzMUrI8x1W3upte2QDDk/LUmoaW9qUN4+496bql9PHrjyRcMDxVfVLi7nlzcE4FfQQieXKVlYt77OOPMgB9BVPUZoBECmGJqhJG7gEdKbMoVkVufWtTNMu2c/wBr/d/dPapgJLZtjnkdKlt7aEFSrbf9qopihuMb92O9XElksgeQZlPA7VMt0hgaGMc+tU7iXI2k/jUlnCzAvG2RTEhiykKyE5XvTLdC0uV4z0pLpVSQr/F3NTaa6rkt94dKCiS/LRDbPzurCZBBcbmHytW3f3CuBLdfdWslriLUpwsQ2bf1rCpudFPY2rCFGtCWAOelZl8xjUonBrbtoCtns24x3zWXqlsVKsFynan0ItqQabpc8jeYjkHrXXWtpMujyvIxMoxis/w2HuJY4sZx+ldl4hgWz0Zyi88Z965J7nTHYi8No32KIP1rpI4/lrC8PEvYxHFdFHwBXmVfiPRo/CUiMXAIrqtKc+Wtc3MmGBFb2kt8ozWb2KsbqHIp4BqOMgjip0rBsYvQVHJypqRiMVGSCCM0Ht4CpdWM65HNUZxxWjcRk8iqEqHNB7dOSKEgFVnXmrrpzUEiY+lB1xKrr7UzHtVhlphSkUMhTLV0ljFtjHFY1jFukFdLBHiIcVSRz1pWGP8ASomXNWGjpmzFUYJlZlqFhirjLULJmky0yqajcCp5FxULDmgtEDc1XlUjNXMc8VXuiMe9K5aiY8wyxquYzk1eZPmNRMmKVzZIp+XzS+XVhk9Kbs5ouOxGBikKZNTYxShcnpTuJohEeTQVbOBVlV56VIqD8aaZmyGOMgZNSCpNvPtThH6VSZmyNTzUq9aPLIqQIaohoFGeKc6Ywacq4p7c4oIZBjNGMVLj2pjii4rDaegyRUeKmiGaoiSLluOasyjOMGorYHNWXXjiqRhIpSttWqpbdVm5UsNo61WCbfrQJFu0HzgDrW9pse68RccVi2a8g11Hh+LfIZMYxUydkcWKkkjbI7DtQAal4yaQ4xXM9TwpSuyBxkVVkTJq4wPNQ+WznAHFS1cVyqkJkcKozXSW0IggVMYJqlYW4WXkVoyhjIMD6VUYWYSkaNsh4PatKLoKqWi/uxmrqcEV200c0nqOzisTxZhrAVtPWJ4p/wCPFaVf4R09zh9dQLpTkjtXkfjB9mkgmMkFuG/GvZNY2/2eS5woHJrzzxrc2l14WliVACnRvxriwcv3hvX+E6v4f3FvN4QtmjbGFPFcF461S/8A7RCbSFB4NdX8LYEn8JILd92M/wA6yPGCXct0toYMqT97FfTUjyZHn0d9MNRjnJOR97mtxfFbw6nDIpOwcFfWqNx4euH1aOGJSHbpXQxeBJ7q4RzJgIPmOK7GotHG27mfPq5vPE8cu393/c/CuxvLr92i9sc1xN1o91aa0PlJCHAPrXf2KQwwqbsZkbGaFa2hnJO5TS9eZRGVKueM1BLaw27ZZ+c9K6KYWwcsijzHFYEtp/pyeZnAPJq0S0UtTtXd1aBSCKyr1bwbY2J4rvyI1iaMYPT5sVRm8qbcNgLL0FXGRLWh5bqnnrGpbO5T19ahvvFOoC2jtvur9K77VdIgaAmU/Ofas268KQNBFNcHcB7YrHESWhth4tJnJ2XiK+EqSEnKdsV1M3iKXUdLaN12ZxmSql9occQVi2cfcAFbMmip/wAI5O5UIyAHdVTSdMyg3Gqa+ifaLe1tHk/eRE9as/Fgxtb6XIi4PPNcv4T1a7urS1t2JdVYg8e9dZ8U7NY9L0+QHJFeRVVoM9iEryQzQVMsUYHXHSvTvDtuYYxu715r4Uxugz7V6vayqIkAHUda8aK949CT0M7xn/x6AivP5H+avQPGBB0wmvOmPNYV9yqY5LqKZflODVAbzfKvUE1da2iiUkHkVRtWYXW/H418/Ncslc9GCTOptyNgPTj1ohuPMldAPlHesCaS5ZhtY7O4retTGLZNuM969OhiFKyMp07allgGPIqleEKpAqfzkz15qheyrk812+0gZcjOQ8RxFywAya43SlkivHGO9d1qbI8p5zXNyxpHcFsgE1y1JK9zaCJWEjDgmqF7HKkTliScVopdRKcZFQavcR/Y3K9cV6WVLmmebmHuxPJNYlb+03kX7wNXZbgXNiDKQHPtRctA11I0uMmsl3Z5tqn5M8V9VGJ4UndFmRgSojP41BcRk3C7xx61bMIQg/xd6p+cpvFDdM05IUJGgrGZPKU8djTLVFRz5jZHrVq/NssCrbtmTHOKp23JIfimi5Cz7ZmBB57URSzQHahwBTJgIoyUOc9/SorO6YS/OM5oEieXDSHzD8zd6kWMpIAo3IaqXshlmynFXtPl2oQ5+U0mUR6qpktsEdP1rO0Kyc3O8np1FbOpqjQlg4K9hWVpE87XWyIEbu+KxlqzaOx0t0+yxYqOV6+9Vrq7trjSgHIV/SrMkbLbusi7nYc1zNzYTfM4BC54pvRFLc6Xw67QyRyRMOvFdb4u1JG0iOOT/WPjiuL0Kwliijl8zv0rqPFcdu2lWbyN++7VzPU0RseG48WcWOmK6NU4FYmh4W2iC9MVvp0FeXXtzHo0fhKsyHPNaWmHBAqrKuansjtesehodFB0FWUqlascDNXo6xkAyQfKaiUVYkGVNQEEKaSPVy8qXEmMgVXB3nGKlnGc+tRW6ky0z3HJRVyKWHJxVWSA4wOtbLx55xVCclD0pFUMRzaGY0bA8ikEZz0q6ZAT0pPOA7UHcpC6ZF+9HFdEi4QCsWCYDoMVoxyOUyBxVxOSu7snKc5qN1pglamNIaozSFYVDIMAmlaTnAqNiT2qS4laTJNQlasN1qMikbIhPFUro5NXZOKpyqW4FJmqKZcjtTTzT5ImBoCN6VLNkQlcmnLHzTtpB6VIgPpSE2Q+TzThFgVYH0pcE9qolsrBDmnAc1Y2Go2WmjNjQOakXFN5A6U5ck9KtEMcOtKOtIAc1IqN6VZmxVQlScVG+Qa0oEHl9OKrXER5Ipsy5tSmGJakYmnNG/YUwxSehqCgGatW6ZNQpC/HFXbaFu9WmRJouQJhalccUsUfSnyeWB8zVZzN6lNoyT05qqbaR5OBjNaBuI06DOKqTXTyA+VwaQXNDSbPzZhEWFdjaW62sOxeprhPBbytrbCUk13+ctWU2eLjp+9YdRSDrUiIXIAHWoUTzBgQvwK1tO08DDOKfYWXRnFaZxGh21ookORkyxBLjCipsA4yKZu86Y+1T+XzTsF7mjaj5BjpVrGBzVe2XbGDU5OSK6IGMgbkVi+KeLIVs1jeKebRajEfAXT3OF8TOV0h8elecX2nNf8AhW7aNvnX/GvRvFabtGkA64rzfSmv20bUYbeMsSOK8/C/GdVb4Tq/gpAIfDfLYbJ/nWh4n8QWNrdGMqplHXIrnPg9eXI0i4t5h86k/hzUPjPSJXaa5lyQOQa+mpao8qWxT1LVIzq0F9EB5Y681r6T4ysf7SZLlxGhHSvK0nnIdGDMmeKo61bzNKrorKe1d0aaaOCU7M9a17xHptsZJI5FdHI21o6XIuowRuzfKeVbHSvGU064OmRTNuIB4B+teteGneDRLdl6YpqHKZuVzTkdReiNxn0NMnQtd5zvTFVFhnyJWY+Zn5eKtRGRdqtxjqaqxLI7ORnumjf7h6j0qu0UkVzJ5YPH3TV60tl+2F4xuQDNQ/2gf30QA3+tMGNllQwh7nJK+1ZOtXd9KkAVStix646VvWVzDJbmORAPY96yPEmpy/2Y0Yg/dDqQKxrRua0ZcpspbWlxZx5wXA61J9jjNpJAFzEw55rz+x1GaJfMMpWH+EEdK7Cz1yM6fJKT+8K9a0lG1MyUr1BLS2/sO3i+wIHMjdcdOa1/iNazXPhuznflx1FYfhq4vHhMsr8FvkyOnNdr4wBuPCIkkG4jHP415FVPlZ60Gro5vw6NiREjHSvR7BsomDmuA8OxebCoWuntLh4H2t2rxovU9CWqNDxjIP7LIzzXnpJrr/FVyJLFFB61x5NZ1dWXAsXMZ2GqUeFyK0bgHac9Kp2yefMVWvDr0W5nbB2Vxv2uTeIAvLdDWnBaz20Pdt1Vba226tFvGUHWutkeMADIAxXXhsJdXYSqo4+5E0WXZSKzjLNO5ABrsbuISgZAx6VlXEKW8Z4AzVfU5qW4/bRSOG1hZ4GLc1gnz5HIGTmuv12QdOtYaEKxyMZ71v8AVjP2xjTW9wqltp4qW2JfTpjIvzY6GttJ0IAbGKztUaNYZBH/ABDtXr5XT9nI8zMJ88dDyy+Uy37KowSafcRLC4Uj6mpb9JIp/NQchqt3ltDcmCRX5YfMK99VdTyHSbiZ7zfuiB09axvLdpWJyPeti9XyZvKT7vrUWpyoIlyoVvatHJMiMGihudHDE8irtvI8qknn2qi6lwXU4FX9PU7Bhc+9A2TFd9sV6L3PrVNYiC20YIq84YKd3boagZi/sOwoEVYF3S8HgmtO4j2RBccjvVOIASegPer0Kec22Q8LRYdzKvmeO33hiR6VN4b1IwzYaPJbv6VNdm3CtE5yRWdaXqxyny0GT3rmnubweh1s2oGaVDInI6iotYvIorTAwd3b0rmtR1CWVQPu+uKq+Y0yJknj1p9B9TvfCcDXZjDSYBPy+1b3jyGKK2skBDSA9c1yfhXek0a+dtBPB9K1fG0fmXlp5U/mOp+asHuaJnZaGCLWL0xXQRg4FYOicWkX0rfh5ANeViH7x6VH4RJFJp9tw/NKwOaIgQ4zWBuzctyNoq5G1Ubb7oq5FxWbETZzwaawG2lANIxGCO9B6mAKFwOuOtFomATSz9eKVPlSg9eavGwruKzLxstxVuQmqU/J96l7lYaly6lYZB5FSIm401xUsJxVI9B7Fy2hBYV1FlZIbfpziubsGAlGa6aG6CRADrWsEeXiZS6Gfc2wRyBVOSHFX55tzZNVJGJPTim0VSbtqQJAC1Nkh29qnJ2jIqpLOc4qbG6epWmIBqLeO9PlOW5qIgHpSsbpjJHQnGaiYx496WSI+lVzEQetQ0axHHYTTCFB4PFNaM9qZ5bA0rF3HsqEdaZtHal8tiKsJbNs3UcorkGQBzTlIpkikH1qRO2RTUWS5ImVcjgUGDuaar7eRyKjeRi3XirsSyYRIDzUoSPHaqe9iKF3Z61SM2i2REO4p6suMAVTKEjOanhDKB8vFMzkXVZdvtVWadV7Vbt4jIOmKjubEg5AyKt7HLzWkZsl8B0Wo/t7Y+7RPB82AKakOOSKix080UhDeyE8Cnw38ucGp1tty8Cl+xjIwKpIzk0y9bTs6DJqC8LF+tTQQlR7Ux0LPzTsZaDI1OzkU2AjcRVsLiOq8EZ800CZqeD4f+JsxArtinzdOKxvBNlm4d8dK7FbPLYxUON2fOY6XvmZFCXYYFbFlZKOWqe2swvOKt7cHAHFWoHnuQ3G3AUVDKccHrU7cVXn5+tNoSKhAWUkCrUYzUGwk5qeM4x6VCQy/FwgFSZzUMXK8VKK6I7GbFrG8Tc2oA61s1n6tAZLcnHSs66vEqm9Tz7xKcaU59BXIeG9Zgg0TVCu3zUXHSus8WnGkyqOuDxXknhdWnttYXbgAc81wYVe+dVZ+4bvwMvxdT6kZcHDcD8a7jWZ4bi9Fsyja3rXl/wLAXU9SjAxhq77xRayQxNcrncOa+konkT2K03h2wTUECqmG5IzV+70DSHaMPGhPfmvKL/xFfJdFnLjnjirMfiWW/Cr5hRh3rtSZyO19Uej+LtG0qLw+8VqUVlxjFL4fs7eHRIwHDEDkelcHqljq1zYC4Ds0I561o+EPtHzPJMSg6irtoZvyO0sXaWaRmXI7DHSsbUZZF1IRgfIT0FbMckwjkCLjcODWLsfzShJLk9cU0JmyZ4LOUKvzEj5vyrItYVklnkkTbuNWkgMNvIsvzS0xCJofLhOJB196aJY77EJc5cHbyoFV/7QtBDJBqAG3oq4qGFbmxDGRiPbrVS7hjuLe5uXJ3LjtUVFoaUiWPQrbVoFeAhYxnBq3FoNvb2pt2O6Ru9WPCRCaXECu0HODnrWx5LO7ybf32OKlyfLYLLmOcsJbiwBs5wPLzxXaa55c/gljEMDjj8a4bTLW/vNTu4rhicEYyOld1LZPD4LlRzuYf41wVvhZ3UviRh+GV2RoT0rsJLVJ4g6/eFcdob7YR7V1um3G7I6jFeG1qeqtjmvEjFJVjPbrWFurV8Qy+dqEh9KyKzmWjbdQykHvTbWJYMkdTS8ijdWbhFu5Sm7WHDHnhx1q3OS+NprIMzB/l5NSC9nDBVizXVSpohN3NZSQB61kauxcnaeBV5ppXh4Ta1Zs8TrA2/lzWko2G2cdq7t5mKor+prQ1dDvzWYx4rC4XFZMn3qtcxFYWZj2qcOc8daZqUc7Wx2jqK9DCrU48RJWPP9RcvciOFflJ5FQXZ8m9VMYHcVd1MraTDIzMP0rPlTz5PtL9G616sIO5wOehXum3zkduwqlqGOM9quwxh51HY9KhuLY/adj9K2tYyUjMi3SuETv0rYgVrf90/zZqisQjk/dH8avFZQobqx71aJeoRzM8uG5x2pl4wDYQ4Jp1uCzZHDetMWJ/OyDuWgVhbRR5gMh4NaMxWGHaP4+hqskBeZOwHf0qzqEaggDlB1NNAzn9QBBPOS1V44PLGc5B7VszWxueIecCsuBG+1qJOQDzWLWpaZNHaebMiONpPSku7QW18sf8GetbFlB5moqyj5V70niS2UahFs4BNVJKwJts6Lw7pUTXUWJBjHA9Ki8Q2osrxQjli7CpdI0qVLqHbOSCOvpUviS38vULaMtvbPWuGpodcI3O00qIx20I9RW7APlFZVgP3MYHOAK14AcCvHrO8j1acbRJCOKEB3CnbTQFOazRRqWx+QCrsfSsy3fgetaER6UMRaSkaMls4pY+ee1SVJ00K3s3czp4yTikEeFq+6AjNQOh7DimevTxcZFCReapTCtOaM4PFZ8yMD0pM9GlUiVSvbFTIh29KYetXbaMOMHrVROiU9As0bf0rXiIwMmoI7coMipkHPNao4p2kxsuCeKjPSp3XimFKGEWkQkZFVpYs81e8s0xo2PalYrmMuRfmpuwGrcyDNMEfNOxqpFVojUTxeorQ8rio/K555pWLVQz/KyeBT1gBq1IgQ1CZQKOUrmYiwCpXwI8L1qPzM00sRyKfKS2yS2tElkAPetSXQ1MO5DzWbAWByK04dQkRdpq1FHJVnK+hgXNm8DMCKr+WfSt2djcPlhTRaKw6UchpCq7amMIzjml8utg2QqI2nPAo5C/apmcq9KvxHdGFxS/ZsdRU8UQUjNPlM5z0LOnRZxkVcuFQIVIGagtPlHFOuuTx0rRROCTdzDuIB5hAqWC1TjdVtYsnJFSKgBqXE15tCBoUVcKKYIhnpVt0z0pI4/mFFhKQ1Iht6VXaEKxrT2BUPrVWUZOKGg5iuUyhAqOKAhiw6CrTFUX5qdBaXN+4jtozg9TUtEzrKK1Z1vgKPdE7joa7BVC1m+G9OXTLBIm+/jmtfZuGRQkfN4mpzzbQkLg8U4jPSo9m08UE8cnFVc5QlHNUpdxNXC4KkVVYjdWbZSHR8rtIo2noKFI654phLb+OlMp7F+1+4BmpyveqkZIwQKsByRzWqMmOqOdd8Lr7U7JzTiDsY+1Kp8Io7nknjMsElTovOa8+8FpBqMWrw2p2so+c+tdv49Yst0EPY15v8J5xb3mtRuOWH+NcFC3OdlX4B3wVmS38Y6hZoOS3FejeI5ZgWE3CE815j8IsR/E+5Vh95jXpHjmY75YlGVFe9Sex5c9gXStK1G3RZIkIYda5/VvAdiiF7Rwki84pbG9jt7TzfMxtHArnbnxfLJcYcnBPXNegoOxyOcTpYZbqx0V7e4jJjHGaZpU0HmQfZ+5+atm017T9Q8LyRu6tMy/dxzWV4OtU8iWSQYYHgVSM20zq7263RLFGNshH5VgtqKtfLAByDya3SFjtjLMcEjr6Vy1lt/tGWUgMg/ipolnSyMHhcuQcDiuftxLHduQCGq/FvljPXyj901SS++zxyLn5+1UiGaGlF7q+C3XK981L4mS1NnLHYlWkP3wKz9MvjuKOhZ5M/N0qiYZYvtcp3NCejVlV0NaRoaJJHHpcSL8uc55zW9p043bOmOjHvXA6PFdNZhoifLySOfeul0x2mmRrg4K8VXLeInpItjVUfWpbS3AWQY59a6y5kZ/Cc+4ZbHJrzmbTZoPE32uP5Ym6V6LC4/wCEYlMg6jmuGuvdZ20viRxejPgbRzzXRW03kQOxPaub07DTHZ61t34EdnweSK8F7nr20MS6k82Rm65NVDUpPFRkVlIaNmkp2KQ8CswIRH8+7vV2MjAyBUAqRTWsZtATnOOKq3eGiPrVxcbKpzjKnFbc9wZxuspgmsBwc4rptbXBPFc1KwDHIqOogjkELgkZxTbq6aRDtOB9Kq3Mi4JFOfULb7IEUEyHtivTwbRwYpO2hyGrbJb1iwyw6ms7VF2RxtD/AKo9Md63NUtkW0nldv3pqhFZuPD8c8yfLn5TnrzXsRaPNsyjFC4dJG/KrElqXnLY+Y1oXECrHEQuFPQ5ouJEjVmnwMDirbTRCvcy4rGFWcyff/lTTviyqfMrUQ+ZI7bSfLPentujQ54I6VBqhZIYI4BuOJD2qLZHDhUbLmpBEHfMrYIpbhUjkBXkd6BkZJM4VT1qze25ESRsevU0mnwBpy4HA6H0pl48ks2D0XvTJK1kWtbz5vmi71DcWwudVY265jPatOwh+1BICfnfvViO2S1u5YYf3hGMkVk3qaqOgzyls42XoWHJ9Kz3tZLkrK5I2n71Xrgb5dv3fTmlvbiIWyxq3z/xGrnsOEdTpfD9o6SQyF9wPaovEibvEFqijjNXvDu57SF2OcdKztWlB8VQoP4TXBVeh2U1ZndWahUQewrWtxwKyrVsqv0rWtj8gryaiuz0k9CUjigDmlNCjms0hEsIO4VpREVnxDkVeipMC9D900/FRw9KlqWA1ulNxmpKjbIPFSUm1sRumT0qF4Fbg1a4xUZ60rm8MROPUoSWQzkDinW8DROCBmrlFNTsdkcfK1mPWT5cEUB8VHTSxHStFVNY4tE+/PGKM+1VvNI7UfaADz0qvao2WKgyz+FNkbCE1GLyPFVp7gMDtp+1RpGvBle4JZuKapYVE7P2pqtIDzT9pE6VWh3LJc9+lRNOVPA4q9YCJyPOq9Jb2bL8uCaPaIn28Ezmp52Y8VBtJPtW1PaR7vlFQG2x0FHMjdV4WKCofQ1MsbHHFX44yMArVuNOmU4q00RKvErWkOcZFWHtM8jrU65A4XAp/mMBwpJrRNHJKqm9yqtqaeLcj61KZ3A/1ZqM3Mh/gNO6M/aLuMMR6d6QxdqXzpCfummtJIeiGjmQ1UXccLfPWmPAcjFPQynjaakWOUt900uZCdZWGwRHOB1p7wMW6GrlpCysCw4q6FX0o50c0qyuZC2rEY21Itkc8itNv9kUm0sMd6PaxI+sIzjaACm/ZgpzWmIM9TSiFelQ6yIlikjImRsfKM1FFp087ggYB71vrGmcbatWcW5vlFZ+1uYSxj6EGleG4Ttaf5j6V1VlZQ2yBYowKbZJgDIxV4EDgVpFHn1a859RSAcUoJHSkoBGcE1p0ME7jXY45FRHnipHXmo+nWpYys+VJ5qJMs1SXJqCE96ye5aJ5BtIGakTp0psY8wfN1p6jBFUhFmP7vNPBFNiGQKXZg8VsjNjx1p8h/cvjrg01eKHGY2+hon8Io7nivi9t8l0Bz1rzLwIWj1vUFHBbrXpPi0bLu5H1rzTwmwi1+9L8Z/wrzaHxnZU+Es/DnEXxTAPALH8eK9p8TaLFeW1y+PmAyK8B8H3ez4nRMvGWODXuWq3lxbagfPk/cSAcH6V79LoeZLU82tNJuJ47heVjU4ArEfw8BOF35lB5FejXBjiD+Q3LVkadZs99vn65zmvRhPQ4pQ1K9t4RlsbY3U021FGdtR6E88lx9ntyVyfzrqfEReXSSqvwuMmsrQfs8kkVxaMCY+HPrVXuRy2N65Ml3a/ZGGJFHJrlpIpoBIifMCfmxXVarcfZ/nUfvXHFcvY6gqXEsmc8/MDTixWOg0MhNMwRkYO7PasR4QJpG6bTxmtOS+jEAKDCnpjvWNe36PEI2IBXqauJMkdVpUFteIHKgOo6elV9XBghltFAMXd6wPD+pyAuijcp96k1C/dtOks4HzK5+YntWNZGlJE0Nl9ntEOn3AfOeMVJ9nmEEbs2JVOWrFijk0xI4mlJ3cg1uRvJd7Q5wp71cH7tgnHUydQ1HUrvVIkjBW3Q816cZA3hFnA6rXnOuwX1rJFLbkC3YjfxXoojZ/B4EYySorjxPws6aO6OR01dp3D1q1fTs0YWq9mCikNwaLk5Ir5pvVntLYpnrSYp5U0mDQ2I2B1oPNKgJpDnt1rMYzpUickGkKnHNTxKMU0Fhy5xTXT5cY61KBzilYCtoiOP8QKq59a5CcAsa7DxPgMa5GXrxT6gV9qhlLdM1q6hDaDTT5ca7iOtZEjYZVJ6mrOuL5NmFB4I4Nd+G3OXEWOR1GF5xhQcjt61YuLi3Xw1DbKd0ueR+NUp9RniV1QZ96zJr+F4olQYlzzXqpnnNGvqI8qKFMc46Vg6jM7zJuBCirss00kgMvzY/SnXKw3AzMwjX1xWlzOwW9zEUMFv8x7GoJmdp9r8Ee1S6THBDcOwbdCO9Pv5I5XC253L3bFMLFWUNJt2csOtOuPmSONhlqlheKSPJbYydBVa5DOfMj4Hr6UxmpAqWcWGbcX6LTNTTbYFsjB6iqdlG8qbpG5HSnKkk2FkOUHWgXUk0WVxI8xX7i8Vo+ErZmiuJpFyzk7Sax7efyknwmAfeuj0G8gGmCOJgHHU1l1N4vQ5XVo7iG+fOSc8UW0CzGMO/z+ta3iuVlMZUZI/ix1rJtrZhb/AGh2Kqe9XJ6E9Tv/AA/gQIiHcqjk1gKWuPF5fsprS8IzeXZzK/JxxVTRbdm1SW4PO4159Z6HZR3O+sucVtQgY4rG09SccVtxj5K82W56Ceg6nrSJzyakVeazewrjozz71bjPAFV41+ercadKybGmWIsirIqCMcipvSkUOzTTQaSgBpFNwak60beKloaI2BA5plTEcUwrx0qeUq4w1G1SnpTMZNFiiBjUbLmp3Qio8UguQsuB0qM8Cp35FQsDSKUiBiaQH1pzKc02ldlqoyRGIGKlR8d6hU076UrsPassq9TK4xnvVMNxUiNVKTD2su5pROp/hq1Gy55WsuN/l461Zhk+Yc1amyHVl3NeARnqoq5HHEf4RWXE/Gatwy46mtVIylUn3Lhgi/uCmNbxddoqRX3AU7GeK0uzP2su5VeGMdFFQ+UmfuirrJUJXmolcPbS7lcKu7G0U8IB2FOZcNzTlHFZ3Y/ay7jce2KNtOA5pSOKLsTm2RkAUDrTiKTFTdi5mPAyKAuKVAcU9VLHAq0hNiKu44Fa1hb45qKztc4PetmCHaoraEDKUh0S47VIQQKVRg0pPbvXQloZsFxt5600g5p2DSZFFwGyy4GMVEDuFSsoYVDI3kgsegrOcuUpLmKWoSCOJie1ZWmaglwzAHOKj1bUftCuqDAFZ/hoK7sQO9ckaynLQ3dNxR2Nucr0py53fWoojhcAVKMkg11IwZcj+7gdakCmq8IIGasCQg4xW0WZtAeKU8ofpSFsinLyDj0qp/CJbnjPjaEi+nwOteLC6FlrF67Hbu7ete7eOVK38pUZrnPDfwssNUWfW9cuB5BBYR9MYrzqPxnXN+6eOeB2ZvG1tMoJ+Yn6V6t8Q7y+nuYvJbCoBnFcR4dSxi8fXk1gudOtzhD+FJ4j8RyTajM0LfuugFe3Rlc8+atqdRZ61B9kBmYAqO5qzpuuW9xKRA4ZU7+tePaxdSLEiNIVLmq0epzaGyiKQuH5NehFo5JanrnibXxHpM0cTcNXNeDNclUtBkhiwz71yWo+J11GNUdOo55pnhjUja36yMMj+VWpKxDiz6DuWExs5sjAByCa5jxBBBLe3As5BuGCVHeuHu/E9zNefJMRGvQelUNW8R7b0y28h3nrTTRNj0u1uEm0nY7eW6/drJaPzd7yNkn7p9K5fSNZNxbSCd8Y+6agfX2VWhV8r2NUpITR19pO+mSB2Od3erWuXUdokM6kAynk1ymmaqtwmy5OcdBVDxBqnmiNEPyqfWpk0y4I7tp4v7QhW5kyjj5T6VrXEUsIUwHdB1XmvP4Z/tF1bRq2FA+9n2rqLDV2jsjDIwaNf1qVJItq5NcaxdXdxFZFvlLcivZLEeXoCoey9K8I0u8s7zXBKsgEwPyrXtdg7z6IxX7xXpXLiHeLNqS1OWeVTM4HrUMpyeKjCulxIJODnpUhBJr5ma95nqxeg0A5oxTgDSN1pDNMZFHelJ4pBSuMcBmnqCDxTOe1OU54qkwJ096JOBTFbHFK5zWiYHJeKec9zXHyNjNdl4oXCE1wdy7tIIYF3zSHAFaRB7GPqd5/xNYI4zkg9q1NfhuJbb7RK+IwB8tbp8K6d4b0s6hrMqy3rjIBPSuZ8QTtPpIcttRvu/SvRw29jhr7XOall3ZWM5H0qlZWSNdGSdgMdquReXZxHyjudv0qjFIhuHM/3j0r07HAT3sq+WoXk561FrARrCPDbWFQ3DiKFjjg96q3uHtY2jYlT1p3A2NPs9tqqwS+YH+8OmKkllSxMiKBIpH5Vi2NyYIjDG5y3WrEpe2jH8W7ue1FxMsxNCbWSRvv9hSbka0ZPugdTVad0jhREGGbqaWJlBYNyMU7iNLTADby7zkDoahFwU3DOU7VWhuBt8tPunrRdFFtCqjc1HMgsWJY42sHeJxuPWq+nMwO2Nv3ZPBqgokFuwydvpRYCbccfcFQ5ItI7XVkhbSkadQJB90ZqheslzbQRQgBR15qle3S3sCRxyfvBxiqfmG1dI3OWHWplMtI7e1g8qw2R/LI4wDUemw6npNwxvbRvsxPyyDmqdnelNMM07fKnK16v8IPEUHiCwu9M1FEkQr8hIGa4qz0OuiUdLxJGrJyDWyi/JmsW2VbXUrm0T7qN8orfiUmMYrzpM7Rsa4qZR04oCcU8Jjms3IRKi98VKnWmKeKUVmUiwtSqx7VAnpUrY27hwB3ppXdht2Vx24ZxUN7eW9ioa6lVAfeuD8a+LJYf9F0hsyg4Zh2rnYNG1/xCyfamcZ6Z4r0qWCuryOOeJ6RPT5vEelwQ+abkFTUthr2n6ghNtOpHvxXARfDjUSqq90QncU+6+H+oWdsZNPu2dl5KDjNbvB07EKvPqemg7lyvI9aAPyrzzQPGM2lyRaXrKFWBxvNehoyyRrJGcowyDXnVsPKD0OqnXUtxjLnpTQvNKzovDMo/GkLArlSDn0Nc7hLsbKa7jHU4qBuuKsHOOaYVBrJpmlys1RN1qwy1C4pDIiKYy96kPSm4qRkYBzTulKaSkDFB5qRSKiHWng80A9iZG+bFWk9R1qipw2amjkOeatEmpDICKso/IrLRs9KsRNhhzWkWRI3IJPl5qyhyeKy4myBitCBsitUzJk/tUcicVKBmhgdtNklR1JHFCjAwakZTTCOaxaKFC9xQQcUq8CnYyKaEQmk71KyZpAnNTbUBYxu4rTsrQsQSKhs7Ys2cVu2iBQPWuiEbkSkLFbhF6c1Mox16U7GaTBNdCjYybEbrxQB60vfFIwOKoRmatfPaSJx+7PU1Zt7hbhAYzmnXtul3A0br24Nc1aTtp14YHztzxXmVZTp1L9DoilJHTsSFzUTfvI2DelOikEqDaeDUNy5igZh1ArepLmhcUVaRz0kIbzFVetQ6ND5M7LjvWloaCcSOTkk1I9mY7rfH93vXDhKT5rs6as7qxfQdMfdpmqXC2lmZB94dBTUkwwPRRWPuk1PVirnNvGeK3xFaz5Y7mMIJ6s19B1B76LLrtI7VsryaqRQLCFEahQasxD1rrw6ko6mNV3ehJgGkX5Se4pSRVK7uvstvJK/YcVvN6GaWp5V8Sr3y7i4WPhvWuF1/wARXsXgyG1tZ2US5DY+tdH4tL34upjya4O+iP8AYdvuXILH+dcVP4rnVLWNipo0Kado8pHMsgya4y/juG8wRqTk5r0dLUm3UY+XHSqj6apbhRXTHEcjMJUrnl14l1PsEiMSvSmSQyyY81CcV6ZLpwyfkH5VWk0xWGCg/Kt1jTH6uebNEQx2KSe3FX9NQhTuBzXbx6PCF5jGaeNGiHRKtYwX1c4S6EyMSqnBqjCsjTksCRXpj6VGF+6KgGkR5OEH5VaxhLw7OCLTAtt3Bf50gZw46k1339kxnjYKY+jxk/co+uC+rXOM+2yRDPIHaoZroSLjcc12U+iQSJsK1nyeG4i2U4qli0xfV2Y1pqUy7DGTla1bLVJEhkLtncOeaenhwr9w8/Sp18KXE67Ucin9biHsGYNjdSw6ol1G5XDZ617d4M+J6213BZX64tpPlDGvONP8A3pmUu/H0o8T6FNpF9aW+7fIWGMduawniVLQ3hRtqe7av5b6hugwVcZquFrOsZWa6hiY5ZUGfyrTyCeK8qo9TrjsMYYFREZNTSdKiFZoZo4pQOaKcBzQAUIDmlxSjgc0wFPSnqMjmmdelPGe1XEo5vxguIPl615o9zLDrsAtuZ+ce1ep+IYTOB6CvN7C2DeOQjjgZwPwreGpnJnG+NNT1K+18Q3czOIyML2pfE97JJb20CZCqORW3q9itz4vuUxgqRx61cudCikwzLk10xrKmzGVNyR58Hk2Z5qvJv3hsHNejf2BBtxtpreHoW/hrdY5HP8AVmee3TtcQhFBzTNki23ltGTXo0fh+JOQgzUy6NGGDeWDSeNGsOeVpbT+YTsY+laciTSxhPKORXpC6ZH/AM8x+VSppkeP9WPyqfrhX1Y8ylsbmZAPLOR0qePT7spgoa9J+wKv8AqWPTlcj5R+VL66x/V0edRaNcYJ21KNCuGGDzXpP9mhQcCnCwAHSoeMkH1dHnMXhybksevapF0CaNSB0PtXoqWIHUU4WSnjFR9akylQR5nF4ZcSb+Qe1TP4XaRw7E7q9LSwH90VOtivHy1DxMivYo4CHw8Wh8qViUPaug+HNu+l+IpYoxhEHT8K6E2qLyRhQMk1mabIkC6lqZ4TgKfXtSVWUtzWMFEs2cnn+Irpl6ZrroB8grj/AAjCzQG7kGGlJxXYwfdxUTZQ9Rz0p/4U5E9aeFz2rFsBqAHrSnAOKa5xgZrH1vxPY6IQLsgu3QVpSpym9CZTUdzejBJG2sHxxrK6Roz7T+/cYUZrLTx3pyHepyW7elcl4u1WDXLu2aBsqG5FelhsI1K8jkrV7qyND4e6FNfXv9pXqkRZyuec16kmwyp5ahVHGQKpeHFRdHgjSMBAtXwwRtrfdPSuqrPWwUYaXZLK7KmM80nmCGPA6tSMASCw+lOKB2GRwKyub2Rx/wASNAtLnRZNRZRHcR4IcVw+n+LdX/stLWxRndflVq9W8XaXLrGimxgbZu6mqnhzw7aaLp8cHlq0o+8xFbxlG2pzTg29DzlrPxbKFdkc7+RzRD4g1jw/dJBqaPjvnvXsskpaNQoGB7Vm6hpFnrA2X0Sk44PpS5oS0sHs5rW5l6Fr8GrRjawDntWzjgE9DXket2lx4R8UoIiWtC3yjpXqum3sd9YxyxdxXn4vDqK5onTQqt+6x7YzUMi9hUzD5qjcc15bOwrE4pu7tipH6dM1EfpUlpjW4pM0ppMVI7i0opppwNCAcKkXkcVGKelUSWI2x1qzGwzVEZ7VZj7Zppks1IJAq81oW75T5ayIj0q/A23HvW8WZyRqwNnAPWpyOtVIzwKthvkqzNkTjFQsp7VOeaTb7VLQrkCcnFO74p23FOC8UkguR+1WLSDzHHFLHCXYYFbFjb7AMitIwuxSkSW9uFTpVhV28ipAOKCK6VGxi3caG5qK8uorWPdI23NP2nNVtQsUvoij8Goq8yj7pUbN6j4LlZlBQgg1MrZPNc1NbXmnD9zlox2q3Yaqk2BIdr+hrjp4xp8s0bOldXRtMKx9c0z7Xh4ziRenvWtG4kQEHINU7+6WFCBjcelbV6lPkvIUIyvZEViWit1WQYbvT5ZY5F2OwBP6Viy6q8SnewDdqoSX0cjl2kIJ6YrxauZRj7qOuOHk9TStNPmsrl5Ypso38NadvM8it5i/hXKjVZFkypJU96v2viKH+Pg1FHMoxepU6DaJvEOoNaR7Il5fireg2pgtUZl5fn6VWlubTUwDtyV5qzpmpxySeQVKkcA100pxq1eYzmuWFjZLcgZqRGx1qs7YIOakQ7l4PFexzJI47XZZyD0rD8WMV0uTbWsp5AzUOs24u9PlXHJFTKakg5bHj1wgeJ0PO7NcQ0sS3EmlX37tHP7pzXoV9a+W7L3B6Vw3irSxqIwo2yLypFc8HZmu5ptpd3YRqLiEmIj5XXnIqI20cgITqPXis/w34+1Pw0q2WuW32qzXgMR0FdtY6j4S8ToGtpltrhuoOeDW7pqWqFzWOSksyP4c0z7GD/DXbXXha5gRntJluIuoAIrHERMhjkTY47GsZUnEfMmYH2H/AGakWxHpW8tt3A4qQW2e1SM55rAEfdpn9nDn5a6X7N7Un2fHandgcydP5yRUclkB25rpmg46VG9uCKG2ByUtpg421AbXngV009qM5xVYWvPI4qoslmVDZZxxW1YWG0jC9adaxb5VjgRpZD0wK6zTPC2t3gDCEWsR/jYinZyJuilb20VrH51y4UAZArlrPw9d+I9fm1i5iMenQcqzfxV6aPC2j6eRP4g1NJivO3OP5VxnjjxqurFdC8JwfuCdrOoxxWqhyq7E5XKvh2UXWo3UqconGa3B1qrpGmppOmpCpzIRlz6mrIPrXLN3ZqthGOabig9aWoGaI604daQCkPFNASE+lNBOaZk08EUwJVNLTAacuSeKpBcq6gmUzjntXlmv79P18X8Sng/NXrlwu5DnmuE8R2W6Vvl+U9a1jKxEtTjvEB26hBrtiC8R/wBao/Kum0+W21KBZLaRSSOVPGK51Tc6LOXSLz7JvvxmrNvYaLqbCbS746fcnqhBIzWsoqZKlY6FrFl5NH2Mg8isxbbxTpy5hZNQgHQggcVPb+KfLkEWr2L2rdN3LVhKi0aqaZdFsM9KcLZfStGF4bqES27h0Pp2oEYzUcrQXM8Wwz0qVLYHAxV3yuM4p0a/MBiqQmUzZA9qFttvQVqBPXpTvLB7VQGX5XqKPKB6CtLyfammHB6UhFIQjHSnJByDjirewdTwKwNT16WO4Nno8P2ifoWzgLQo3Fc2xCFGWIX3Jqnd6lYWak3Fyox6c1y99a3zr5mt6uttH12KAT+lZi6h4dsZP9FtpL+f3LDmtPZoOY6Oa+udf/0fTEMNn/HO3HH0NUNUlju54dE0o7reI/vmHc9ag8/XtdjEUcf9nWJ/hGDkV0WiaTBpkASAZf8AiY9TTbUdhrU0tLt1iiSOMfKowBWxGvSqtlGQMmtAL0rBu5RKh4xTqI0qTys01G7FJ21Od8S6tFpNm0zsA46CvJrq31TxhqJmjUmIng+lbXxQuzdamljFnIPzAd67H4fWLQaXGrJtOOeK93DUlThzHmTm6krFHQfhxbx2if2jJvkI646Vo/8ACuNNG2WGTbIpz9a6tnPCDoKfl1IDcZ6VTqu5qqKtqOijS1s44U5CDFQXcDzqHRsN6VYPzjmjO1QBWUtXc2SsrEcfmOoR+oqVH2DB696iAbk1Im2ZSc81IyVWxyTxTCQz8HINER3cNwBTWj2kEHimIUZRskcdqAAzjYelOOHixToEwfm4osO5578bIdlhZzomHJ61q+BkeLw9b+Z1YVg/FmS+vb+3tYbdmtUPUd6yYPE2paSkMEsbCEcAYrSrT54WORTcKlz1E8nI6VE6knFZujeIrTUIkTeFmI5BrWxlhjnNeJVoyg9T04VVNEJGB61Cw9qtMuOaiZeawaNrlZlFNIqdkNRsOKlodyOgEE0MKjBxSAsAr60A+lQbhmnqc8imBOGIFSxyZODVdTUidaZJdjk7CtGFjtFZEZORWjbtkgHpWiZLNWGTOAavxtkCsqL5XrUslDnOfwrRMykSdKcBU8kWAKhIIOKszuMK1JGu7pzSYq/YwbsZoSG2TWdvjDYrRQYxxSxR/LgjFPC4HFdMYmTYlI1K3AptWQI3TimAkGnnpUTEUroaHNhjggEVmX+iQ3RDIfLf2rQ25HBpMHFYVKMJ6s1jNoqgCwsyGbO0VyNzcy3Ejsr9T8q1qeJbhyyxA4Xuay7O1jWTzi+T/KvmsxrPm5Eenh4WXMxsWn+eR9rl+bsKnhtre2nWPbuHrSXgM7xtETletSpdINiyDD+prx9nqdDd9iy0VuBgxjFZd7p0G3zYuD12itQEsAxO4DpT4IUQmRhla0SU9ERzOO5maTewLiMjy5B2PetyFVLh/LG7sazrywgvYmlgXEi85FP0e6YxFJRjHGK9HDSdF2ZlUXOi9LqMUcvlSNtNTy3SpEGiJY+lZUukC9vlm3bY/T1roYLaGCNVQV60HOoc0+WJmWrXtxMHZSsYrbU7oip7io2k4woAFLETnFdNKnyswnK5wPiG28u6fjArj9QttzZUV6V4rtc5kQVxlxAM8jipqKzCDOXe2imBS5iDKfUdKxL3wfZSv5trI1u/qpNdpJbg59KiFvsbNKM2jSyZxaT+KfC5Wa1unntl6g9xXY2Otpr+mJfmMRzxcSD60zUIWnCwoeG61XhtBpmn3sMA6ld2PrW6qcy1IcTozFlVIGMinpFU9oha0iLdcVftdNuJ+I4yc1na4mZnk54xTGt+K6m38O3Dn5hg1ZfwzJj7/wClVyMXMcM1uSOlQvAcdK7seGH2nc/6Vj6jphs3KOKThoNM4+4TbkmsSSV72/W2ify4xy7+groNdUiJtnauE0u7LarNbn5TJxShuW1oei6X4ts9OtpLbwvpX2uaMYefPf8AGsi/1nxjrUhD3BtYT/CAOK7D4K2sEFnf2LoplGDyOean1yw+zXzqBhSfSt22tjHqefr4SmnIk1K7kmJ6jJFbOmafaabGRawBXPU9TWs77U5FUXkxkgVlJtmiI5HLNzQDxUYyTk04Viyhe9B4pvOafjNSBpKe1IwNIOtOBzxTAZigdakK4GaYBzTAeDU8XSqw61Zi4xVILjplyuDWDqtmJFPFbxbPWq12oMXSrJZxD2uyXlQVPYiq93oGn3oBeLY3qpxXQzwjccimCICjmaBJHJnQdRsD5mlX7D0QjOfzoXxNeWZFt4k04TwHjzQB/SusdewNV540nidZ0VkweorSNXUHE5e9RdInh1TQ5C2myn97F/drtYNs0CSKOGGa4KNhb6RfIBmBmG0fjXfaIhXR7cN97FVUSauCJBDxR5WDzVtVoZa5x3KwTtUgXFOxilouK4KBTWQEGlY4UkVXaU5wTRcLmT4nuGt9PIiba7kKDXPa0t1o1va6fpAxdXIJeY85rW8WgvpxdeSjAn86n1Mpe2emX8QB2ggmuinsQzk7PwcjSiXVZnuJTyQSRXWWGlWNoo8i2XI9eav+UH2HsRVuOEYrOTdy1YqCDcRhQF9B2qdIMAdqtKmO1OEfPFZu5Q+1jAHSrLLjGKWFNqjIqRx8ooQBGSOtSs2EOOuKgB6U524rWG5MtjxLxDcrH8QQ8i5QNyDXr9k3yRtEMKQK8v8AiDpxtddTUNmUzk12fhDxHBqdskTMEdRjBr3YPnp6HmRfJN3OolUk7xwfSkWdpvlIqSNw68cgdPenRxgZO2snBnWppgp2/KR16U1lIJx1NNd/nHH0NKxYkEUmirokGI1+bnNRRRZYlHxnoKefmIyOtMKbWUxtkUhMldQGC5w1WPKJX5jwarPyQ2cmpA7yY9RTAD8rbOuac27KgcGkUKZQT1pZJPKf5h1oGPGyTCyqpPYkVnalounX7L9rgUjsRxWhKgJDr3oBDgq447UKTRLgnueKeOdKn8O62Li03G1Y/KR2rv8Awhq6anpkREgeQD5q0/FlhFd+HboTIDtHyk9q86+Ez4v50HIDY61Vemp07nNCThUsenupzz0qJ0OM1bkye1RkcV4MlZnrJ3RUYcVC4q261C647VmykyqRUbLU756YqJ6ksgfrjvUkRzTWUZzmkQEGgCwKkQ5OKjXpzTlPNMkmV2De1XYpelZ/mY6ipkk6E1SEbltIOrHrWhbylHBWsKJsqDn6VqWcgZa1izOSN9Z/MjGaaear25yvFWoELmtUYsfDHuYcVs2kQVRxUNpb4wcVoKpUdK2hEhyHDpRSUhNbWIEbrSFeOOtO7e9JyO1JiK1xPFAMSuFPvVCbUIIzuL8Va1PS4dQdWlz8vvUT6NayKFZOPrXnVo1W/dOiHIlqVBrMDfcarNvfR3J2o3zDtUkeiWcY+VP1qSLT4IJN8Aw3eojTrLctyg9jk9WbOslZR8rdBVW0jlivWDLhD71c8TQmPU0dRgt0asqc3Syo0jfKK+ex/u1HzHpUdYaG+ETHI2juazdRgN2y+Qc7e4q5aSfawq44A5NSNZ+XGzWpyR1FcypuotEHPyPUzY4btsAnO3pUtnPcFzHMDg1p2sZubZSoKSjt61ei02Rox5gya7cPl020zKeJiQ26KLcjbtyOeetYgk8uWSJRtZuhrrV00BWzyD09qoXmgpIdythhXp1sDJpNGFOur6lGynMEO13BartrdbsB2FUB4bZmIaUmpI9FmjkyJiV9MU6casNGVKUJGnLKFUtnin2swkHrUIsSVCl+aljs2t14Oa7abk3qc02ug3VYRNavx0FcHdRfOwHIr0K4+a3cd8Vw86/vGA65q6qIgY8kOe1Rvbnb04FawhJ7ZFWrew89ljz949fSudGlzjVl23uwcnBxW34d0o6npcqsP3kjDJ+hpfEOlx2nim3gi+6VJ/Suh8CgQ28uR0P9a6IWM5SZ0Nr4etoVTPOAOK1YYIoU2ooGKUShhmo2kweDXQlEybbLBPAx1qJmqMSHnvWXd6gFmMeeaU5JDSNhTmuc8VR5TfWvaTiQdaz/ABTg6eWrOTvEuO55nqqB8jrmvMtcibTvEEM3QM1en3Xz3CqOTnisP4l6A8NlaXW35gf61hDc2b0Oj8AX32bxXCvRZxz+Vd74vtsgSAc15DoErQ+J9KI/zxXtHic7tOB74FdD2MepwE6iqMqj86vyNubiqFycMcVgzREBGDRR1FJWbKFHNSAGo0HzVMDUgWVNOHWiigB4+7TaKKYBmpgx2UUU0IehyKSf7tFFaIDGuQCx4qB+BRRQyStI3IqrrlwYNLYgcnjNFFKG5TMVrVJIbK36LIST713sEaxxRxqPlAooraYkPIwaWQYWiisgZA1JRRSJEPIqGRAetFFAFLUbRZrSVH6FTWL4MzLod7bSHcID8p/Giit6ewG7anfaRMevNX4+lFFRLconUZqRVAIoorNiLiqMU2bpRRSKKxYg1KORRRVIDH1/TINTtJIZl4A4NeRX1tLo2osIJzhTwBxRRXr4KTtY8/EpG/pPju9t/wB0V3Y711GleKpn+d4sk+9FFem4o44yZLb+Kjcawtp9n2hj1zXVcBwCM7qKKwqJHVSk2Onk2jgVXyfyoorBI6JMlkGYwRxV2HCxjjOaKKGgjqiqPlmOO9TNhxluSKKKjqadBz8bVHenuoYD2oop2Fcw/Gl19j8NXRC7uMV5b8M2P9sDy/l3Ek+9FFdFRfujg/5ensbsMAY59aZRRXzk9z2Y7Ebdahb71FFZFETj5qryCiikUQt1pB1oopFEitxTgeaKKESGeamH3aKKoRPbuc4rUtJCHAFFFaIUjdsOpFb9hGODRRXRA5pmuigLxT2oorpic7EpAPmoopjQ5hgUyiimNAaaelFFSxiZqKRiATRRWdRtFxRk69apPYvO33lGRXJ2Mv235JR8oOKKK+cx8Iynqj0cNJ8rOltLNYk8uM4z3rSt9OWFtwbIbqKKK7sFShbY5q0ncvxwxKAVQA1IrY4oor2IxSWhyNg0hHFGcjJ5ooqmBTkcgkDikdiEoorKSBMoSSMJMg9KtpOzgA0UVityhZfmjYdM1g/2OryM5fqemKKKckCFk09II8g5qnayeXdrxzmiiueWjNDN8UjPi23bvtP8qsaBIY7GQpwSf60UUReombtjqLlcEZq8lwXcAjrRRXQiGWCcA/SuHuLhn1qZegBFFFOSuNHQ6VcHftxTPGc5j00Ed6KKaSsK5wOhf6Xr9vG/Qk11XxItI5NGQOAen86KKiKRV2cBFbiHxZYKp6f4V6/rZ36SwP8AdFFFNgedFyAfrVWc7jRRWLNERg8UUUVDKBetTE7QKKKgD//Z"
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
    """投稿写真のイラスト（遊園地で撮った写真。カップに「わくわくランド」の文字が見える）。"""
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
                     caption="写真を拡大すると…カップに書かれた「わくわくランド」の文字がはっきり読めてしまいます",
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
