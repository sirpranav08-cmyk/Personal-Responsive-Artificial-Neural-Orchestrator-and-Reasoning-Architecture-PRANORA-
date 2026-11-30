import torch
from config.model_config import ModelConfig
from model.pranav_llm import PranavLLM

def main():
    torch.manual_seed(42)
    config = ModelConfig()
    model = PranavLLM(config)
    x = torch.randint(0, config.vocab_size, (2, 32))
    y = torch.randint(0, config.vocab_size, (2, 32))
    logits, loss = model(x, y)
    loss.backward()

    count = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print("PRANAV LLM architecture test passed.")
    print(f"Device: CPU (requested configuration)")
    print(f"Logits shape: {tuple(logits.shape)}")
    print(f"Training loss: {loss.item():.4f}")
    print(f"Trainable parameters: {count:,}")

if __name__ == "__main__":
    main()
