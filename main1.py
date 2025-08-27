import os
import json
import sqlite3
import subprocess
import webbrowser
import requests
import speech_recognition as sr
import pyttsx3
import threading
import time
from datetime import datetime
from typing import Optional, List, Dict, Any
import logging

# LangChain imports
from langchain.prompts import ChatPromptTemplate, MessagesPlaceholder, SystemMessagePromptTemplate, HumanMessagePromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import ToolMessage, HumanMessage, AIMessage
from langchain_core.runnables import RunnableSerializable
from langchain_core.tools import tool
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_core.messages import BaseMessage
from langchain_community.tools.tavily_search import TavilySearchResults

import imaplib
import email
from email.header import decode_header
import google.generativeai as genai
from PIL import Image
import pyautogui
import pytesseract
import tempfile




# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class SQLiteChatHistory(BaseChatMessageHistory):
    """SQLite-based chat history implementation."""
    
    def __init__(self, db_path: str = "Rex_memory.db"):
        self.db_path = db_path
        self.session_id = "default"
        self._init_database()
    
    def _init_database(self):
        """Initialize SQLite database for chat history."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                message_type TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS agent_context (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                context_key TEXT NOT NULL,
                context_value TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.commit()
        conn.close()
    
    def add_message(self, message: BaseMessage) -> None:
        """Add a message to the chat history."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT INTO chat_history (session_id, message_type, content)
            VALUES (?, ?, ?)
        """, (self.session_id, message.__class__.__name__, message.content))
        
        conn.commit()
        conn.close()
    
    def get_messages(self) -> List[BaseMessage]:
        """Retrieve all messages from the chat history."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT message_type, content FROM chat_history
            WHERE session_id = ?
            ORDER BY timestamp ASC
        """, (self.session_id,))
        
        messages = []
        for msg_type, content in cursor.fetchall():
            if msg_type == "HumanMessage":
                messages.append(HumanMessage(content=content))
            elif msg_type == "AIMessage":
                messages.append(AIMessage(content=content))
            elif msg_type == "ToolMessage":
                messages.append(ToolMessage(content=content, tool_call_id=""))
        
        conn.close()
        return messages
    
    def clear(self) -> None:
        """Clear all messages from the chat history."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            DELETE FROM chat_history WHERE session_id = ?
        """, (self.session_id,))
        
        conn.commit()
        conn.close()

# Tool definitions



@tool
def analyze_screen(question: str) -> str:
    """
    Take a screenshot, analyze it using Gemini Vision, and answer the user's question about the image
    in a voice-assistant-friendly format for Rex.

    Args:
        question: The user's question about the screenshot (e.g., "What is the video title?")
    Returns:
        A concise, friendly spoken answer.
    """
    genai.configure(api_key="AIzaSyDaM0twsGt6Rv5M2pY4ze4lZlKc7IQWuiQ")

    vision_model = genai.GenerativeModel("gemini-2.5-flash")

    # ✅ Initialize Gemini Chat LLM for voice phrasing
    # llm = ChatGoogleGenerativeAI(
    #     model="gemini-2.5-flash",
    #     api_key= "AIzaSyDaM0twsGt6Rv5M2pY4ze4lZlKc7IQWuiQ",
    #     temperature=0.3
    # )

    # # ✅ Voice-friendly prompt
    # context = "You are a helpful AI voice assistant. Respond in a clear, friendly, conversational tone suitable for voice output."

    # prompt_template = ChatPromptTemplate.from_messages([
    #     SystemMessagePromptTemplate.from_template(context),
    #     HumanMessagePromptTemplate.from_template("Convert this into a short, voice-friendly response: {query}"),
    # ])

    try:
        # 1️⃣ Take screenshot
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"rex_{timestamp}.png"
        screenshot = pyautogui.screenshot()
        screenshot.save(filename)
        image = Image.open(filename)


        gemini_prompt = f"""
            You are analyzing a screenshot. Please answer this user question using ONLY the information visible in the image:

            Question: {question}

            If the information is not visible in the image, respond: "I could not find this information in the screenshot."
            """

        response = vision_model.generate_content([gemini_prompt,image])
        extracted_answer = response.text

        # print(extracted_answer)

        # # 3️⃣ Format for Rex voice assistant
        # pipeline = (
        #     {
        #         "context": lambda x: context,
        #         "query": lambda x: extracted_answer
        #     }
        #     | prompt_template
        #     | llm
        # )

        # final_response = pipeline.invoke({"query": extracted_answer, "context": context})

        # Optionally, delete the screenshot after analysis:
        try:
            os.remove(filename)
        except:
            pass

        return extracted_answer

    except Exception as e:
        print("xxxxx")
        return f"⚠️ I encountered an error while processing the screenshot: {str(e)}"
    

@tool
def read_and_summarize_emails(max_emails: int = 3) -> str:
    """
    Read and summarize unread emails from Gmail using Gemini.
    Returns summaries of the most recent unread emails.
    
    Args:
        max_emails: Maximum number of emails to process (default 3)
    Returns:
        str: Formatted email summaries or error message
    """
    try:
        
        # Set Gemini API key
        genai.configure(api_key="AIzaSyDaM0twsGt6Rv5M2pY4ze4lZlKc7IQWuiQ")

        # Initialize Gemini model
        model = genai.GenerativeModel('gemini-2.5-flash')

        # Connect to Gmail (use environment variables for credentials!)
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login("lvinithreddy@gmail.com", "wqxw daxk nwei ldjv")
        mail.select("inbox")
        
        # Search for unseen emails
        status, messages = mail.search(None, "UNSEEN")
        email_ids = messages[0].split()[:max_emails]
        
        if not email_ids:
            mail.logout()
            return "You have no new unread emails."
        
        summaries = []
        for num in email_ids:
            status, msg_data = mail.fetch(num, "(RFC822)")
            raw_email = msg_data[0][1]
            msg = email.message_from_bytes(raw_email)
            
            # Decode headers
            from_ = msg.get("From", "Unknown Sender")
            subject, encoding = decode_header(msg.get("Subject", "No Subject"))[0]
            if isinstance(subject, bytes):
                subject = subject.decode(encoding if encoding else "utf-8")
            
            # Extract body text
            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        body += part.get_payload(decode=True).decode(errors="ignore")
            else:
                body = msg.get_payload(decode=True).decode(errors="ignore")
            
            # Generate summary
            prompt = f"""Summarize this email in 2-3 sentences:
            
            From: {from_}
            Subject: {subject}
            
            Body:
            {body[:3000]}  # Truncate to avoid token limits
            """
            
            response = model.generate_content(prompt)
            summaries.append(
                f"✉️ From: {from_}\n"
                f"📌 Subject: {subject}\n"
                f"📝 Summary: {response.text}\n"
                f"{'-'*50}"
            )
        
        mail.logout()
        return "\n".join(summaries)
        
    except imaplib.IMAP4.error as e:
        return f"Email login failed: {str(e)}"
    except Exception as e:
        return f"Error processing emails: {str(e)}"


@tool
def search_tool(query: str) -> str:
    """Search the web using Tavily API."""
    try:
        tavili_key = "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"
        tavily_tool = TavilySearchResults(tavily_api_key=tavili_key, max_results=5)
        results = tavily_tool.invoke({"query": query})
        return str(results)
    except Exception as e:
        return f"Search error: {str(e)}"
    
@tool
def search_in_browser(query: str) -> str:
    """Open a web browser and search for the given query in a new tab.
    Uses Google Chrome if available, otherwise default browser.
    
    Args:
        query: The search term to look up in the browser
    Returns:
        str: Confirmation message or error
    """
    try:
        import webbrowser
        from urllib.parse import quote
        
        # Encode the query for URL
        encoded_query = quote(query)
        
        # Try to use Chrome first
        try:
            chrome_path = None
            
            # Find Chrome path based on OS
            if os.name == 'nt':  # Windows
                chrome_path = (
                    "C:/Program Files/Google/Chrome/Application/chrome.exe %s"
                    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe %s"
                )
            elif os.name == 'posix':  # Mac/Linux
                chrome_path = (
                    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome %s'
                    '/usr/bin/google-chrome %s'
                    '/usr/bin/chromium %s'
                    '/usr/bin/chromium-browser %s'
                )
            
            # Try possible Chrome paths
            if chrome_path:
                for path in chrome_path.split():
                    if os.path.exists(path.split()[0]):
                        webbrowser.register('chrome', None, webbrowser.BackgroundBrowser(path))
                        webbrowser.get('chrome').open_new_tab(f"https://www.google.com/search?q={encoded_query}")
                        return f"Opened Chrome with search for: {query}"
        
        except Exception as chrome_error:
            pass  # Fall through to default browser
        
        # Fallback to default browser
        webbrowser.open_new_tab(f"https://www.google.com/search?q={encoded_query}")
        return f"Opened your default browser with search for: {query}"
    
    except Exception as e:
        return f"Failed to open browser: {str(e)}"
    

@tool
def execute_command(command: str) -> str:
    """Execute system commands safely."""
    try:
        safe_commands = {
            'list files': 'ls' if os.name != 'nt' else 'dir',
            'current directory': 'pwd' if os.name != 'nt' else 'cd',
            'date': 'date',
            'time': 'date' if os.name != 'nt' else 'time',
            'disk space': 'df -h' if os.name != 'nt' else 'dir /-c',
            'memory usage': 'free -m' if os.name != 'nt' else 'tasklist',
            'network info': 'ifconfig' if os.name != 'nt' else 'ipconfig'
        }
        
        if command in safe_commands:
            result = subprocess.run(safe_commands[command], shell=True, 
                                  capture_output=True, text=True, timeout=10)
            return result.stdout if result.stdout else result.stderr
        else:
            return "Command not allowed for security reasons."
    except Exception as e:
        return f"Command execution error: {str(e)}"

@tool
def open_application(app_name: str) -> str:
    """Open applications."""
    try:
        app_commands = {
            'notepad': 'notepad' if os.name == 'nt' else 'gedit',
            'calculator': 'calc' if os.name == 'nt' else 'gnome-calculator',
            'browser': 'start chrome' if os.name == 'nt' else 'google-chrome',
            'file manager': 'explorer' if os.name == 'nt' else 'nautilus',
            'terminal': 'cmd' if os.name == 'nt' else 'gnome-terminal'
        }
        
        if app_name.lower() in app_commands:
            subprocess.Popen(app_commands[app_name.lower()], shell=True)
            return f"Opening {app_name}..."
        else:
            return f"Application {app_name} not found in available apps."
    except Exception as e:
        return f"Error opening application: {str(e)}"

@tool
def get_weather(location: str = "current location") -> str:
    """Get detailed weather information including temperature, conditions, humidity, and forecast.
    Location can be a city name, zip code with country code (e.g., '10001,US'), or 'current location'."""
    try:

        API_KEY = "f09c8818b978dbb75c0a83da4c21767b"
        
        # Get base URL for current weather
        base_url = "https://api.openweathermap.org/data/2.5/weather?"
        
        # Handle current location using IP geolocation
        if location.lower() == "current location":
            ip_response = requests.get('https://ipinfo.io/json')
            if ip_response.status_code == 200:
                ip_data = ip_response.json()
                location = ip_data.get('city', 'guntur')  # Default fallback
            else:
                location = "guntur"  # Fallback if geolocation fails

        # Build the API request URL
        complete_url = f"{base_url}q={location}&appid={API_KEY}&units=metric"
        
        # Make the API request
        response = requests.get(complete_url)
        data = response.json()

        # Check for API errors
        if data.get("cod") != 200:
            error_msg = data.get("message", "Unknown error")
            return f"❌ Couldn't get weather for {location}. Error: {error_msg}"

        # Parse the weather data
        main_data = data["main"]
        weather_data = data["weather"][0]
        sys_data = data["sys"]
        wind_data = data["wind"]

        # Convert sunrise/sunset timestamps
        sunrise = datetime.fromtimestamp(sys_data["sunrise"]).strftime('%H:%M')
        sunset = datetime.fromtimestamp(sys_data["sunset"]).strftime('%H:%M')

        # Build the weather report
        weather_report = (
            f"🌦️ Weather in {data['name']}, {sys_data.get('country', '')}:\n"
            f"• Current: {weather_data['description'].capitalize()}\n"
            f"• Temperature: {main_data['temp']}°C (Feels like {main_data['feels_like']}°C)\n"
            f"• Wind: {wind_data.get('speed', 'N/A')} m/s, {wind_data.get('deg', 'N/A')}°\n"
            f"• Sunrise: {sunrise} | Sunset: {sunset}\n"
            f"• Cloudiness: {data['clouds']['all']}%"
        )

        return weather_report

    except requests.exceptions.RequestException as e:
        return f"🌩️ Weather service unavailable. Network error: {str(e)}"
    except KeyError as e:
        return f"🌪️ Weather data incomplete. Missing key: {str(e)}"
    except Exception as e:
        return f"⛈️ Unexpected weather service error: {str(e)}"


@tool
def get_time() -> str:
    """Get current time and date."""
    now = datetime.now()
    return f"Current time is {now.strftime('%I:%M %p')} on {now.strftime('%B %d, %Y')}"

@tool
def control_volume(action):
    """Control system volume with improved Windows support"""
    try:
        if action == 'up':
            # Send volume up key 5 times (each press increases by 2%)
            for _ in range(5):
                subprocess.run(['powershell', '-c', '(New-Object -comObject WScript.Shell).SendKeys([char]175)'], shell=True)
            return "Volume cranked up. Hope your neighbors appreciate good music."
        elif action == 'down':
            # Send volume down key 5 times (each press decreases by 2%)
            for _ in range(5):
                subprocess.run(['powershell', '-c', '(New-Object -comObject WScript.Shell).SendKeys([char]174)'], shell=True)
            return "Volume lowered. Trying to be considerate, I see."
        elif action == 'mute':
            subprocess.run(['powershell', '-c', '(New-Object -comObject WScript.Shell).SendKeys([char]173)'], shell=True)
            return "Muted. Blessed silence."
        elif action == 'unmute':
            # Same as mute since it toggles
            subprocess.run(['powershell', '-c', '(New-Object -comObject WScript.Shell).SendKeys([char]173)'], shell=True)
            return "Unmuted. Back to the noise."
        else:
            return "Valid volume actions: up, down, mute, unmute. Not rocket science."
            
    except Exception as e:
        return f"Volume control failed: {str(e)}. Even I can't fix Windows' audio quirks."
    

@tool
def take_screenshot() -> str:
    """Take a screenshot."""
    try:
        import pyautogui
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"screenshot_{timestamp}.png"
        pyautogui.screenshot(filename)
        return f"Screenshot saved as {filename}"
    except Exception as e:
        return f"Screenshot error: {str(e)}"

@tool
def get_system_info() -> str:
    """Get system information."""
    try:
        import platform
        import psutil
        
        info = {
            'system': platform.system(),
            'release': platform.release(),
            'processor': platform.processor(),
            'cpu_usage': f"{psutil.cpu_percent()}%",
            'memory_usage': f"{psutil.virtual_memory().percent}%",
            'disk_usage': f"{psutil.disk_usage('/').percent}%"
        }
        
        return f"System: {info['system']} {info['release']}, CPU: {info['cpu_usage']}, Memory: {info['memory_usage']}, Disk: {info['disk_usage']}"
    except Exception as e:
        return f"System info error: {str(e)}"

@tool
def add_numbers(x: float, y: float) -> float:
    """Add two numbers."""
    return x + y

@tool
def multiply_numbers(x: float, y: float) -> float:
    """Multiply two numbers."""
    return x * y

# Tool registry - easy to add new tools
AVAILABLE_TOOLS = [
    search_tool,
    # analyze_code,
    search_in_browser,
    read_and_summarize_emails,
    analyze_screen,
    execute_command,
    open_application,
    get_weather,
    get_time,
    control_volume,
    take_screenshot,
    get_system_info,
    add_numbers,
    multiply_numbers
]

class VoiceAgentExecutor:
    """Main voice agent executor with LangChain integration."""
    
    def __init__(self, api_key: str, max_iterations: int = 5):
        self.api_key = api_key
        self.max_iterations = max_iterations
        self.chat_history = SQLiteChatHistory()
        
        # Initialize LLM
        self.llm = ChatGoogleGenerativeAI(
            temperature=0.5,
            api_key=api_key,
            model="gemini-2.5-flash"
        )
        
        # Create prompt template
        self.prompt_template = ChatPromptTemplate.from_messages([
            ("system", (
                "You are a helpful voice assistant named Rex powered by Google Gemini. "
                "You can help users with various tasks using the available tools. "
                "Be conversational and helpful. If you need to use a tool, use it. "
                "If you already know the answer, respond directly. "
                "Keep responses very concise for voice interaction."
            )),
            MessagesPlaceholder(variable_name="chat_history"),
            ("human", "{input}"),
            MessagesPlaceholder(variable_name="agent_scratchpad")
        ])
        
        # Create tool mapping
        self.name2tool = {tool.name: tool.func for tool in AVAILABLE_TOOLS}
        
        # Create agent
        self.agent: RunnableSerializable = (
            {
                "input": lambda x: x["input"],
                "chat_history": lambda x: x["chat_history"],
                "agent_scratchpad": lambda x: x.get("agent_scratchpad", [])
            }
            | self.prompt_template
            | self.llm.bind_tools(AVAILABLE_TOOLS, tool_choice="auto")
        )
    
    def execute(self, input_text: str) -> str:
        """Execute user input and return response."""
        count = 0
        agent_scratchpad = []
        
        while count < self.max_iterations:
            try:
                # Get response from agent
                tool_call = self.agent.invoke({
                    "input": input_text,
                    "chat_history": self.chat_history.get_messages(),
                    "agent_scratchpad": agent_scratchpad
                })
                
                # Check if there are tool calls
                if not tool_call.tool_calls:
                    # Direct response without tools
                    response = tool_call.content
                    
                    # Save to history
                    self.chat_history.add_message(HumanMessage(content=input_text))
                    self.chat_history.add_message(AIMessage(content=response))
                    
                    return response
                
                # Process tool calls
                agent_scratchpad.append(tool_call)
                tool_name = tool_call.tool_calls[0]["name"]
                tool_call_id = tool_call.tool_calls[0]["id"]
                tool_args = tool_call.tool_calls[0]["args"]
                
                logger.info(f"Using tool: {tool_name} with args: {tool_args}")
                
                # Execute tool
                tool_output = self.name2tool[tool_name](**tool_args)
                
                # Create tool message
                tool_message = ToolMessage(
                    content=str(tool_output),
                    tool_call_id=tool_call_id,
                )
                agent_scratchpad.append(tool_message)
                count += 1
                
            except Exception as e:
                logger.error(f"Error in execution: {str(e)}")
                return f"Sorry, I encountered an error: {str(e)}"
        
        return "I couldn't complete the task within the maximum iterations."

class GeminiVoiceAgent:
    """Enhanced voice agent with LangChain integration."""
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.executor = VoiceAgentExecutor(api_key)
        
        # Initialize speech recognition and text-to-speech
        self.recognizer = sr.Recognizer()
        self.microphone = sr.Microphone()
        self.tts_engine = pyttsx3.init()
        
        # TTS lock to prevent concurrent access
        self.tts_lock = threading.Lock()
        
        # Configure TTS voice
        self._configure_tts()
        
        # Initialize recognizer settings
        self.recognizer.energy_threshold = 300
        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.pause_threshold = 0.8
        
        logger.info("Voice Agent initialized successfully!")

    def _configure_tts(self):
        """Configure text-to-speech settings."""
        voices = self.tts_engine.getProperty('voices')
        if os.name == 'nt':  # Windows
            # Try to find a female voice
            for voice in voices:
                if "female" in voice.name.lower():
                    self.tts_engine.setProperty('voice', voice.id)
                    break
        else:  # Linux/Mac
            # For espeak, you might need to install a female voice package
            try:
                self.tts_engine.setProperty('voice', 'english+f4')  # Example for espeak
            except:
                pass
        self.tts_engine.setProperty('rate', 250)
        self.tts_engine.setProperty('volume', 0.9)
    
    # def _configure_tts(self):
    #     """Configure text-to-speech settings."""
    #     voices = self.tts_engine.getProperty('voices')
    #     if voices:
    #         self.tts_engine.setProperty('voice', voices[0].id)
    #     self.tts_engine.setProperty('rate', 150)
    #     self.tts_engine.setProperty('volume', 0.9)
    
    def speak(self, text: str):
        """Convert text to speech with proper threading."""
        print(f"Assistant: {text}")
        
        try:
            if os.name == 'nt':  # Windows
                self._speak_windows(text)
            else:  # Linux/Mac
                self._speak_unix(text)
        except Exception as e:
            logger.error(f"TTS Error: {e}")
            print(f"[SPEECH] {text}")
    
    def _speak_windows(self, text: str):
        """Windows-specific TTS using SAPI."""
        try:
            import win32com.client
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            speaker.Speak(text)
        except ImportError:
            with self.tts_lock:
                self.tts_engine.say(text)
                self.tts_engine.runAndWait()
        except Exception as e:
            logger.error(f"Windows TTS error: {e}")
            os.system(f'echo {text}')
    
    def _speak_unix(self, text: str):
        """Unix-specific TTS using espeak."""
        try:
            os.system(f'echo "{text}" | espeak')
        except Exception:
            with self.tts_lock:
                self.tts_engine.say(text)
                self.tts_engine.runAndWait()
    
    def listen(self) -> Optional[str]:
        """Listen for audio input and convert to text."""
        try:
            with self.microphone as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                print("Listening...")
                
                audio = self.recognizer.listen(source, timeout=8, phrase_time_limit=10)
                
            # print("Processing speech...")
            text = self.recognizer.recognize_google(audio)
            print(f"User said: {text}")
            return text.lower()
            
        except sr.WaitTimeoutError:
            print("No speech detected within timeout period")
            return None
        except sr.UnknownValueError:
            print("Could not understand audio")
            return None
        except sr.RequestError as e:
            print(f"Speech recognition error: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error in listen(): {e}")
            return None
    
    def start_listening(self):
        """Start the voice agent main loop."""
        self.speak("Voice assistant Rex is now active. How can I help you?")
        time.sleep(0.5)  # 1
        
        while True:
            try:
                command = self.listen()
                
                if command:
                    if any(word in command for word in ['goodbye rex', 'exit']):
                        self.speak("Goodbye! Have a great day!")
                        break
                    
                    # Process command using LangChain executor
                    response = self.executor.execute(command)
                    if response:
                        self.speak(response)
                    else:
                        self.speak("I didn't understand that. Could you please repeat?")
                else:
                    print("No speech detected, continuing to listen...")
                    
            except KeyboardInterrupt:
                print("\nShutting down...")
                self.speak("Voice agent stopped.")
                break
            except Exception as e:
                logger.error(f"Error in main loop: {str(e)}")
                try:
                    self.speak("Sorry, I encountered an error. Please try again.")
                except:
                    print("TTS failed, continuing...")
                time.sleep(1)

def main():
    """Main function to run the voice agent."""
    # Configuration
    API_KEY = "AIzaSyDaM0twsGt6Rv5M2pY4ze4lZlKc7IQWuiQ"
    
    try:
        # Initialize and start the voice agent
        agent = GeminiVoiceAgent(API_KEY)
        agent.start_listening()
    except Exception as e:
        logger.error(f"Failed to start voice agent: {e}")
        print(f"Failed to start voice agent: {e}")
    finally:
        print("Voice agent terminated.")

if __name__ == "__main__":
    main()







