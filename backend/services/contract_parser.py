def split_into_clauses(text):
    # تقسيم بسيط
    clauses = text.split(".")
    
    # تنظيف
    clauses = [c.strip() for c in clauses if len(c.strip()) > 30]

    return clauses