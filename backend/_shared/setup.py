from setuptools import setup, find_packages

setup(
    name="shared",
    version="1.0.0",
    packages=find_packages(),
    install_requires=[
        "psycopg[binary]==3.1.14",
        "pyjwt>=2.8.0",
        "bcrypt>=4.1.0",
    ],
)