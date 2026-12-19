"""Split text into overlapping chunks."""
import re


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 100) -> list[str]:
    """
    Split text into overlapping chunks.
    
    Args:
        text: The text to chunk
        chunk_size: Target number of tokens per chunk (approximate, based on words)
        overlap: Number of tokens to overlap between chunks
    
    Returns:
        List of text chunks
    """
    if not text or not text.strip():
        return []
    
    # Split on sentences to avoid breaking mid-sentence
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    
    chunks = []
    current_chunk = []
    current_size = 0
    
    for sentence in sentences:
        sentence_size = len(sentence.split())
        
        # If this single sentence is larger than chunk_size, force it into a chunk
        if sentence_size > chunk_size:
            if current_chunk:
                chunks.append(' '.join(current_chunk))
            chunks.append(sentence)
            current_chunk = []
            current_size = 0
        # If adding this sentence exceeds chunk_size, start a new chunk (with overlap)
        elif current_size + sentence_size > chunk_size:
            if current_chunk:
                chunks.append(' '.join(current_chunk))
            # Keep last few sentences for overlap (approximate)
            overlap_sentences = []
            cumulative = 0
            for s in reversed(current_chunk):
                s_size = len(s.split())
                if cumulative + s_size <= overlap:
                    overlap_sentences.insert(0, s)
                    cumulative += s_size
                else:
                    break
            current_chunk = overlap_sentences + [sentence]
            current_size = sum(len(s.split()) for s in current_chunk)
        else:
            current_chunk.append(sentence)
            current_size += sentence_size
    
    # Add final chunk
    if current_chunk:
        chunks.append(' '.join(current_chunk))
    
    return chunks
