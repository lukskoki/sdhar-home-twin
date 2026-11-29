"""The activity model as a service for the digital twin (python -m ml.service, or the Docker image
built from ml/Dockerfile). See "Running it as a service" in ml/README.md.

  core.ActivityService  the model behind a simulated clock: events in, one estimate per resident
                        and simulated minute out
  mqtt                  the MQTT side: replayed events and the replay clock in, estimates out
  api                   the HTTP side (FastAPI): health, model card, latest estimates, events in
  smoke                 end-to-end check against a running service, over MQTT
"""
