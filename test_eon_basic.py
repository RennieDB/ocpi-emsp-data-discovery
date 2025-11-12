import requests

url = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations?limit=10&offset=0"

headers = {
    "accept": "application/json",
    "Authorization": "Token IcM6Lp630wDDgTh9Kt6GT6G3oMKHARmETgP5MsSnEMaYqMmdZSzbXlDzNj79Krt9"
}

response = requests.get(url, headers=headers)

print(response.text)

url = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations?limit=10&offset=10"

headers = {
    "accept": "application/json",
    "Authorization": "Token IcM6Lp630wDDgTh9Kt6GT6G3oMKHARmETgP5MsSnEMaYqMmdZSzbXlDzNj79Krt9"
}

response = requests.get(url, headers=headers)

print(response.text)