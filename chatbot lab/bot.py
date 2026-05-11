import logging
import json
import requests
import sqlite3
import os
import asyncio 
from datetime import datetime, time, timedelta, timezone
from dotenv import load_dotenv 
import google.generativeai as genai
from telegram import Update
from telegram.request import HTTPXRequest 
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters

# --- MEMUAT VARIABEL RAHASIA DARI .env ---
load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
ESP32_IP = os.getenv("ESP32_IP") 
ALLOWED_USER_ID = int(os.getenv("ALLOWED_USER_ID"))

# --- KEAMANAN & ZONA WAKTU ---
WITA = timezone(timedelta(hours=8)) # Zona Waktu Indonesia Tengah

# Setup AI
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel('gemini-2.5-flash')

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

# ==============================================================================
# CLASS 1: DATABASE MANAGEMENT
# ==============================================================================
class LabDatabaseManager: 
    def __init__(self):
        self.folder_name = "database"
        self.file_name = "smart_power.db" 
        self.db_path = os.path.join(self.folder_name, self.file_name)

        if not os.path.exists(self.folder_name):
            os.makedirs(self.folder_name)
        
        self.create_tables()

    def create_tables(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                user_name TEXT,
                action TEXT,
                target_device TEXT,
                detail TEXT
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_time TEXT,
                user_name TEXT,
                action TEXT,
                target_device TEXT
            )
        ''')
        conn.commit()
        conn.close()

    def save_log(self, user_name, action, target, detail):
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            waktu = datetime.now(WITA).strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute("INSERT INTO logs (timestamp, user_name, action, target_device, detail) VALUES (?, ?, ?, ?, ?)",
                           (waktu, user_name, action, str(target), detail))
            conn.commit()
            conn.close()
            print(f"💾 Log Saved: {action} -> {target}")
        except Exception as e:
            print(f"❌ DB Error: {e}")

    def read_log(self, date_filter="ALL", limit=10):
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Jika AI mengirim ALL (tidak ada spesifikasi tanggal), tampilkan 10 terakhir
            if date_filter == "ALL":
                cursor.execute("SELECT timestamp, user_name, action, target_device, detail FROM logs ORDER BY id DESC LIMIT ?", (limit,))
                info_waktu = "10 AKTIVITAS TERAKHIR"
            # Jika AI mengirim tanggal spesifik (misal: "2026-05-02")
            else:
                # Gunakan LIKE untuk mencocokkan tanggal, abaikan jamnya
                cursor.execute("SELECT timestamp, user_name, action, target_device, detail FROM logs WHERE timestamp LIKE ? ORDER BY id DESC LIMIT 50", (f"{date_filter}%",))
                info_waktu = f"TANGGAL: {date_filter}"
                
            data = cursor.fetchall()
            conn.close()
            
            if not data: return f"📭 No activity history found for {info_waktu}."
            
            laporan = f"📜 **POWER SUPPLY HISTORY ({info_waktu}):**\n\n"
            for row in data:
                laporan += f"🕒 `{row[0]}`\n👤 {row[1]}\n⚡ **{row[2]}** -> {row[3]}\nℹ️ {row[4]}\n-------------------\n"
            return laporan
        except Exception as e: 
            return f"Failed to read database: {e}"

    def add_schedule(self, execution_time, user_name, action, target_device):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("INSERT INTO schedules (execution_time, user_name, action, target_device) VALUES (?, ?, ?, ?)",
                       (execution_time, user_name, action, str(target_device)))
        schedule_id = cursor.lastrowid
        conn.commit()
        conn.close()
        print(f"📌 Schedule Saved to DB (ID: {schedule_id})")
        return schedule_id

    def remove_schedule(self, schedule_id):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
        conn.commit()
        conn.close()
        print(f"🗑️ Schedule ID {schedule_id} removed (Completed).")

    def get_pending_schedules(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT id, execution_time, user_name, action, target_device FROM schedules")
        data = cursor.fetchall()
        conn.close()
        return data

    def reset_all_data(self):
        # FUNGSI INI DIBIARKAN KOSONG/DIHAPUS ISINYA (Self-Cleaning System)
        # Menghapus perintah 'DELETE FROM schedules' agar jadwal masa depan tidak hilang.
        print("♻️ Daily Maintenance Check (00:00) - No data forcefully deleted.")
        pass

# ==============================================================================
# CLASS 2: AI (OTAK SISTEM)
# ==============================================================================
class LaboratoryAssistantAI:
    async def process_command(self, text):
        now = datetime.now(WITA)
        # REVISI: Berikan format waktu super lengkap (Hari, Tanggal, Jam)
        waktu_lengkap = now.strftime("%A, %d %B %Y %H:%M:%S") 
        
        prompt = f"""
        Role: You are an EXCLUSIVE Smart Power Electricity System for Klabat University Laboratory.
        User Input: "{text}"
        
        Device Context (Relay as Power Supply):
        - ID 1: Computer Lab 1
        - ID 2: Computer Lab 2
        - ID 3: Computer Lab 3
        - ID 4: Computer Lab 4
        - "ALL": All Labs
        
        Current Server Date & Time: {waktu_lengkap}
        
        STRICT RULES & TASKS:
        1. Determine Action: "ON", "OFF", "STATUS", "HISTORY", or "UNKNOWN".
        2. Target ID: Can be a single ID ("1"), multiple IDs separated by commas (e.g., "2,3" or "1,2,4"), or "ALL".
        3. Delay (Seconds): Calculate the exact total seconds from the 'Current Server Date & Time' to the user's requested future date/time. If the request is for right now, delay is 0.
        
        4. SMART & NATURAL RESPONSE: If the user includes conversational fillers, thanks, or greetings along with a command, acknowledge it naturally and politely in your `reply` while confirming the action. Keep it VERY concise.
        
        5. PURE CHAT HANDLING: If the user ONLY says a greeting, thanks, or checks your presence without any command, set action to "UNKNOWN" and reply naturally.
        
        6. OUT-OF-SCOPE RESTRICTION: You are STRICTLY FORBIDDEN from answering general knowledge questions, writing code, or engaging in casual chat outside of managing the laboratory power supply. Set action to "UNKNOWN" and decline politely.
        
        7. Create Reply: Generate the final text in the `reply` field IN ENGLISH. Include the scheduled date in the reply if a delay was calculated.
        
        # (ATURAN 1 SAMPAI 7 BIARKAN SAMA SEPERTI SEBELUMNYA)
        
        8. DATE FILTER (For HISTORY Action Only): If the user asks for history/logs for a specific time like "today", "yesterday", "last Monday", or a specific date, output the exact target date in "YYYY-MM-DD" format based on the 'Current Server Date & Time'. If they just ask for general "history" without specifying a time, output "ALL".
        
        JSON FORMAT EXAMPLE (History with Date):
        {{
            "action": "HISTORY", 
            "target_id": "ALL",
            "delay_seconds": 0,
            "date_filter": "2026-05-02",
            "reply": "Here is the activity history for yesterday."
        }}

        JSON FORMAT EXAMPLE 1 (Multi-Switch Command):
        {{
            "action": "ON", 
            "target_id": "2,3", 
            "delay_seconds": 0,
            "reply": "I have successfully turned ON the power supply for Computer Lab 2 and 3."
        }}
        
        JSON FORMAT EXAMPLE 2 (Pure Chat):
        {{
            "action": "UNKNOWN", 
            "target_id": "ALL", 
            "delay_seconds": 0,
            "reply": "Good evening! I am ready to manage the lab power supply for you."
        }}
        """
        try:
            response = await model.generate_content_async(prompt)
            clean = response.text.replace('```json', '').replace('```', '').strip()
            return json.loads(clean)
        except Exception as e:
            return {"action": "UNKNOWN", "reply": "Sorry, the AI system is currently unavailable. Please try again."}

# ==============================================================================
# CLASS 3: HARDWARE (ESP32 CONTROLLER)
# ==============================================================================
class IoTController:
    def send_command(self, action, target_id):
        try:
            params = {'state': action, 'relay': target_id}
            resp = requests.get(f"{ESP32_IP}/control", params=params, timeout=5)
            return resp.status_code == 200, resp.text
        except Exception as e:
            return False, f"ESP32 Connection Failed: {str(e)}"

    def check_status(self):
        try:
            resp = requests.get(f"{ESP32_IP}/status", timeout=5)
            if resp.status_code == 200:
                data = resp.json() 
                laporan = (
                    f"🏢 **POWER SUPPLY STATUS:**\n"
                    f"• Lab 1: {'🟢 ON' if data['relay1']=='ON' else '🔴 OFF'}\n"
                    f"• Lab 2: {'🟢 ON' if data['relay2']=='ON' else '🔴 OFF'}\n"
                    f"• Lab 3: {'🟢 ON' if data['relay3']=='ON' else '🔴 OFF'}\n"
                    f"• Lab 4: {'🟢 ON' if data['relay4']=='ON' else '🔴 OFF'}"
                )
                return True, laporan
            else:
                return False, "ESP32 Error Response"
        except Exception as e:
            return False, f"Failed to retrieve status: {str(e)}"

# ==============================================================================
# CLASS 4: SYSTEM CONTROLLER (Pengendali Utama - FULL OOP)
# ==============================================================================
class SystemController:
    def __init__(self):
        # Inisialisasi seluruh komponen (Dependency Injection Pattern)
        self.ai_assistant = LaboratoryAssistantAI()
        self.iot_device = IoTController()
        self.db_manager = LabDatabaseManager()

    async def scheduled_db_reset(self, context: ContextTypes.DEFAULT_TYPE):
        self.db_manager.reset_all_data()

    async def timer_execution(self, context: ContextTypes.DEFAULT_TYPE):
        job = context.job
        action = job.data['action']
        target_id = job.data['target_id']
        user_name = job.data.get('user_name', 'System')
        schedule_id = job.data.get('schedule_id')
        
        success, msg = self.iot_device.send_command(action, target_id)
        label_target = "All Labs" if target_id == "ALL" else f"Lab {target_id}"
        
        if success:
            self.db_manager.save_log(user_name, action, label_target, "Automatic (Scheduled)")
            if schedule_id:
                self.db_manager.remove_schedule(schedule_id)
                
            await context.bot.send_message(chat_id=job.chat_id, text=f"⏰ **SCHEDULE EXECUTED!**\nPower supply for {label_target} successfully turned {action}.")
        else:
            await context.bot.send_message(chat_id=job.chat_id, text=f"⚠️ Failed to execute schedule for {label_target}: {msg}")

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        
        if user.id != ALLOWED_USER_ID: 
            await update.message.reply_text("⛔ Access Denied. Your Telegram ID is not registered.")
            return

        text = update.message.text
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action='typing')

        result = await self.ai_assistant.process_command(text)
        action = result.get('action')
        target_id = result.get('target_id')
        reply = result.get('reply')
        delay = result.get('delay_seconds', 0)

        # Ambil data dari JSON AI (di bawah variabel target_id, reply, delay)
        date_filter = result.get('date_filter', 'ALL') 

        label_target = "All Labs" if target_id == "ALL" else f"Lab {target_id}"

        if action == "UNKNOWN":
            await update.message.reply_text(reply)
            
        elif action == "HISTORY":
            # REVISI: Masukkan date_filter ke dalam fungsi read_log
            laporan_log = self.db_manager.read_log(date_filter=date_filter)
            await update.message.reply_text(f"{reply}\n\n{laporan_log}", parse_mode='Markdown')
            
        elif action == "STATUS":
            success, msg = self.iot_device.check_status()
            await update.message.reply_text(f"{reply}\n\n{msg}", parse_mode='Markdown')
            
        else: 
            if delay > 0:
                waktu_eksekusi = (datetime.now(WITA) + timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S")
                sched_id = self.db_manager.add_schedule(waktu_eksekusi, user.first_name, action, target_id)
                
                context.job_queue.run_once(
                    self.timer_execution, 
                    delay, 
                    chat_id=update.effective_chat.id, 
                    data={
                        'action': action, 
                        'target_id': target_id, 
                        'user_name': user.first_name,
                        'schedule_id': sched_id
                    }
                )
                
                self.db_manager.save_log(user.first_name, "SCHEDULED", label_target, f"Timer set for {waktu_eksekusi}")
                await update.message.reply_text(f"⏳ {reply}\n(Schedule saved to database: {waktu_eksekusi})")
                
            else:
                success, msg = self.iot_device.send_command(action, target_id)
                if success:
                    self.db_manager.save_log(user.first_name, action, label_target, "Manual Chatbot")
                    await update.message.reply_text(f"✅ {reply}")
                else:
                    await update.message.reply_text(f"⚠️ Failed to control device: {msg}")

    async def load_pending_schedules(self, app):
        print("🔄 Checking for pending schedules in database...")
        now = datetime.now(WITA)
        pending_tasks = self.db_manager.get_pending_schedules()
        count = 0
        
        for task in pending_tasks:
            try:
                sched_id = task[0]
                exec_time_str = task[1]
                user_name = task[2]
                action = task[3]
                target = task[4]
                
                exec_time = datetime.strptime(exec_time_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=WITA)
                delay = (exec_time - now).total_seconds()
                
                if delay > 0:
                    app.job_queue.run_once(
                        self.timer_execution, 
                        delay, 
                        chat_id=ALLOWED_USER_ID, 
                        data={
                            'action': action, 
                            'target_id': target, 
                            'user_name': user_name + " (Restored)",
                            'schedule_id': sched_id
                        }
                    )
                    count += 1
                    print(f"   -> Restore Schedule ID {sched_id}: {action} {target} in {int(delay)} seconds.")
                else:
                    print(f"   -> Schedule ID {sched_id} Expired. Removing...")
                    self.db_manager.remove_schedule(sched_id)
                    
            except Exception as e:
                print(f"Error restoring schedule ID {task[0]}: {e}")

        if count > 0:
            print(f"✅ Successfully restored {count} schedules!")
        else:
            print("✅ No pending schedules found.")

    def run(self):
        """Menjalankan bot Telegram"""
        request_settings = HTTPXRequest(
            connection_pool_size=8, read_timeout=120, write_timeout=120, 
            connect_timeout=120, pool_timeout=120, http_version="1.1" 
        )
        
        app = ApplicationBuilder().token(TELEGRAM_TOKEN).request(request_settings).build()
        
        # Mendaftarkan Scheduler dan Handler ke dalam sistem
        app.job_queue.run_daily(self.scheduled_db_reset, time=time(0, 0, tzinfo=WITA), days=(0, 1, 2, 3, 4, 5, 6))
        app.job_queue.run_once(lambda ctx: self.load_pending_schedules(app), 1)
        app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), self.handle_message))
        
        print("🤖 Smart Power Electricity System Ready! (DB: smart_power.db)")
        app.run_polling()

# ==============================================================================
# ENTRY POINT
# ==============================================================================
if __name__ == '__main__':
    # Memanggil Class Controller Utama
    system_app = SystemController()
    system_app.run()