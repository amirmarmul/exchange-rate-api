FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . .

# Create static files directory
RUN mkdir -p /app/staticfiles

RUN chmod +x /app/entrypoint.sh

# Expose port
EXPOSE 8000

# entrypoint runs collectstatic against whatever /app ends up being at
# container start (bind-mounted source in docker-compose, or the image's
# own copy otherwise) before handing off to CMD/compose's command.
ENTRYPOINT ["/app/entrypoint.sh"]

# Run gunicorn
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "4"]
