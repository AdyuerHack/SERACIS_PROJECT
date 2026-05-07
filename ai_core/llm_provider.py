import abc
import json
import logging
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from core.config import settings

logger = logging.getLogger("llm_provider")


class BaseLLMProvider(abc.ABC):
    """Interfaz abstracta para proveedores de IA."""
    
    @abc.abstractmethod
    def generate_text(self, prompt: str, system_prompt: Optional[str] = None, response_schema: Any = None) -> str:
        """Genera texto a partir de un prompt."""
        pass

    @abc.abstractmethod
    async def analyze_document(self, file_bytes: bytes, mime_type: str, prompt: str, response_schema: Any = None) -> str:
        """Analiza un documento (PDF/Imagen) y devuelve texto."""
        pass

    @abc.abstractmethod
    async def chat_loop(self, prompt: str, system_prompt: str, tools: List[Dict], executor: Any) -> str:
        """Ciclo de chat con soporte para function calling."""
        pass


class GeminiProvider(BaseLLMProvider):
    """Implementación de Google Gemini usando google.genai."""
    
    def __init__(self):
        if not settings.GEMINI_API_KEY:
            logger.warning("GEMINI_API_KEY no configurada.")
            self.client = None
        else:
            self.client = genai.Client(api_key=settings.GEMINI_API_KEY)

    def generate_text(self, prompt: str, system_prompt: Optional[str] = None, response_schema: Any = None) -> str:
        if not self.client:
            return "Error: IA no configurada."
            
        config_kwargs = {"temperature": 0.3}
        if system_prompt:
            config_kwargs["system_instruction"] = system_prompt
        if response_schema:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = response_schema
            
        try:
            response = self.client.models.generate_content(
                model="gemini-2.0-flash",
                contents=prompt,
                config=types.GenerateContentConfig(**config_kwargs)
            )
            return response.text
        except Exception as e:
            logger.error(f"Error en Gemini generate_text: {e}")
            raise e

    async def analyze_document(self, file_bytes: bytes, mime_type: str, prompt: str, response_schema: Any = None) -> str:
        if not self.client:
            return "Error: IA no configurada."

        config_kwargs = {"temperature": 0.1}
        if response_schema:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = response_schema

        try:
            document_part = types.Part.from_bytes(
                data=file_bytes,
                mime_type=mime_type,
            )
            
            response = self.client.models.generate_content(
                model="gemini-2.0-flash",
                contents=[document_part, prompt],
                config=types.GenerateContentConfig(**config_kwargs)
            )
            return response.text
        except Exception as e:
            logger.error(f"Error en Gemini analyze_document: {e}")
            raise e

    def _build_gemini_tools(self, tools_dict: List[Dict]):
        function_declarations = []
        for tool_def in tools_dict:
            props = tool_def["parameters"].get("properties", {})
            required = tool_def["parameters"].get("required", [])

            schema_props = {}
            for prop_name, prop_def in props.items():
                schema_props[prop_name] = {
                    "type": prop_def.get("type", "STRING").upper(),
                    "description": prop_def.get("description", ""),
                }

            params = {"type": "OBJECT", "properties": schema_props}
            if required:
                params["required"] = required

            function_declarations.append(types.FunctionDeclaration(
                name=tool_def["name"],
                description=tool_def["description"],
                parameters=params,
            ))
        return [types.Tool(function_declarations=function_declarations)]

    async def chat_loop(self, prompt: str, system_prompt: str, tools: List[Dict], executor: Any) -> str:
        if not self.client:
            return "Error: IA no configurada."

        gemini_tools = self._build_gemini_tools(tools)
        
        try:
            response = self.client.models.generate_content(
                model="gemini-2.0-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.3,
                    tools=gemini_tools,
                ),
            )

            max_iterations = 3
            iteration = 0
            conversation_parts = [types.Part.from_text(text=prompt)]
            
            while iteration < max_iterations:
                iteration += 1

                function_calls = []
                if response.candidates and response.candidates[0].content.parts:
                    for part in response.candidates[0].content.parts:
                        if part.function_call:
                            function_calls.append(part)

                if not function_calls:
                    break

                conversation_parts.append(response.candidates[0].content)
                
                function_responses = []
                for fc_part in function_calls:
                    fc = fc_part.function_call
                    tool_name = fc.name
                    tool_args = dict(fc.args) if fc.args else {}
                    
                    logger.info(f"🔧 LLM Provider invoking: {tool_name}({tool_args})")

                    # Ejecutar la herramienta usando el executor pasado
                    result = await executor(tool_name, tool_args)
                    result_json = json.dumps(result, ensure_ascii=False, default=str)

                    function_responses.append(types.Part.from_function_response(
                        name=tool_name,
                        response={"result": result_json},
                    ))

                conversation_parts.append(types.Content(
                    role="user",
                    parts=function_responses,
                ))

                response = self.client.models.generate_content(
                    model="gemini-2.0-flash",
                    contents=conversation_parts,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.3,
                        tools=gemini_tools,
                    ),
                )

            if response.candidates and response.candidates[0].content.parts:
                texts = []
                for part in response.candidates[0].content.parts:
                    if part.text:
                        texts.append(part.text)
                if texts:
                    return "\\n".join(texts)

            return "No pude generar una respuesta. Intenta reformular tu pregunta."

        except Exception as e:
            logger.error(f"❌ Error en Gemini chat_loop: {e}", exc_info=True)
            return f"⚠️ **Error temporal en IA** — {str(e)}"


# --- Factory ---

_provider_instance = None

def get_llm_provider() -> BaseLLMProvider:
    global _provider_instance
    if _provider_instance is None:
        # Aquí podríamos leer LLM_BACKEND del .env y retornar DeepSeekProvider, etc.
        backend = getattr(settings, "LLM_BACKEND", "gemini").lower()
        if backend == "gemini":
            _provider_instance = GeminiProvider()
        else:
            logger.warning(f"Backend {backend} no soportado, usando gemini.")
            _provider_instance = GeminiProvider()
            
    return _provider_instance
