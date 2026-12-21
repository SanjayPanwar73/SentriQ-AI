"""Expose the two Fieldwork fixtures only in the development demo service."""
from fastapi import FastAPI

from backend.fieldwork import storefront

app = FastAPI(title="SentriQ demonstration service")
app.mount("/faulty", storefront(True))
app.mount("/corrected", storefront(False))


@app.get("/health")
def health():
    return {"status": "ok"}
