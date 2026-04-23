import requests
import re
import asyncio
import edge_tts
import base64
import tempfile
import os
import uuid

class AIService:
    def __init__(self, model_url="http://localhost:1234/v1/chat/completions", model_name="gemma-3-4b-it-qat"):
        self.model_url = model_url
        self.model_name = model_name
        self.voice = "es-MX-DaliaNeural"

    def llamar_modelo(self, messages, temperature=0.7, max_tokens=500):
        try:
            response = requests.post(
                self.model_url,
                headers={"Content-Type": "application/json"},
                json={
                    "model": self.model_name,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "stream": False
                },
                timeout=45
            )
            if response.status_code == 200:
                texto = response.json()['choices'][0]['message']['content']
                # Limpiar etiquetas <think> si el modelo las genera
                return re.sub(r"<think>.*?</think>", "", texto, flags=re.DOTALL).strip()
            return None
        except Exception as e:
            print(f"Error en AI Service: {e}")
            return None

    async def generar_audio_base64(self, texto):
        """Genera un audio en base64 para reproducir en el navegador."""
        # 1. Limpiar markdown y bloques de código
        texto_voz = re.sub(r"```[\s\S]*?```", "aquí tienes el ejemplo de código.", texto)
        texto_voz = re.sub(r"[*_~`#\[\]()]", "", texto_voz)
        
        # 2. Corregir pronunciación de palabras clave (Diccionario Fonético)
        reemplazos_voz = {
            "Python": "Paiton",
            "python": "paiton",
            "IDLE": "áidul",
            "PyCharm": "paicharm"
        }
        for palabra, fonetica in reemplazos_voz.items():
            texto_voz = texto_voz.replace(palabra, fonetica)

        # 3. ELIMINAR EMOJIS (Filtro de caracteres no deseados en voz)
        # Usamos una expresión regular para limpiar emojis y símbolos raros
        texto_voz = re.sub(r'[^\w\s.,¡!¿?áéíóúÁÉÍÓÚñÑ]', '', texto_voz)
        
        texto_voz = texto_voz[:700].strip()
        
        if not texto_voz:
            return None

        audio_path = os.path.join(tempfile.gettempdir(), f"tts_{uuid.uuid4().hex}.mp3")
        try:
            communicate = edge_tts.Communicate(texto_voz, voice=self.voice)
            await communicate.save(audio_path)
            with open(audio_path, 'rb') as f:
                data = base64.b64encode(f.read()).decode('utf-8')
            return data
        except Exception as e:
            print(f"Error en TTS Service: {e}")
            return None
        finally:
            if os.path.exists(audio_path):
                try: os.remove(audio_path)
                except: pass

ai_service = AIService()
