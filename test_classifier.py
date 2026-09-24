
import asyncio
from app.llm.factory import LLMFactory
from app.prompts.classifier_prompt import get_classifier_prompt

async def main():
    llm = LLMFactory.create_client()
    prompt = get_classifier_prompt() + "\n\nUser: which category grew fastest this fiscal year?"
    res = await llm.ainvoke(prompt)
    print(res.content)

asyncio.run(main())

