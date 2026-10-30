"""The original joke list had unbalanced quotes/brackets that made it a
syntax error waiting to happen (it was never actually wired up to a command).
Cleaned up and flattened here, and wired into commands.py."""
import random

JOKES = [
    "I invented a new word: plagiarism.",
    "Did you hear about the mathematician who's afraid of negative numbers? He'll stop at nothing to avoid them.",
    "Why do we tell actors to break a leg? Because every play has a cast.",
    "Helvetica and Times New Roman walk into a bar. \"Get out of here!\" shouts the bartender. \"We don't serve your type.\"",
    "Why don't scientists trust atoms? Because they make up everything.",
    "Where are average things manufactured? The satisfactory.",
    "How do you drown a hipster? Throw him in the mainstream.",
    "What does a nosy pepper do? Gets jalapeno business.",
    "How does Moses make tea? He brews.",
    "Why can't you explain puns to kleptomaniacs? They always take things literally.",
]


def random_joke() -> str:
    return random.choice(JOKES)
