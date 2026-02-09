import kaleido
import asyncio

response = asyncio.run(kaleido.get_chrome(verbose=True))
print("Kaleido Chrome Path:", response)