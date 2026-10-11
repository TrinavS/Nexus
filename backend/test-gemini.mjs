import "dotenv/config";
import { GoogleGenAI } from "@google/genai";

const apiKey = process.env.GEMINI_API_KEY;

if (!apiKey) {
  throw new Error("GEMINI_API_KEY is missing from .env");
}

const ai = new GoogleGenAI({ apiKey });

try {
  const response = await ai.models.generateContent({
    model: "gemini-2.5-flash",
    contents: "Reply with: Gemini API connection successful."
  });

  console.log(response.text);
} catch (error) {
  console.error("Gemini API error:", error.message);
}