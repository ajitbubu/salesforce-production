"""
Logging utility for the application
"""

import logging
import sys

def setup_logger(name, level=logging.INFO):
    """
    Setup logger with console output
    
    Args:
        name: Logger name
        level: Logging level (default: logging.INFO)
    
    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Repeated setup for the same name must not stack handlers (doubled output)
    if logger.handlers:
        return logger


    # Console handler with formatting
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_handler.setFormatter(formatter)
    
    logger.addHandler(console_handler)
    
    return logger